// G6-P316 / G6-P325: see the edits that put this here (switch_fixes.py / android_fixes.py). The part of the ranges that must be copied in
// its place is returned.
//
// The title writes the corners of its moving objects between draws. Each such page was copied right before its draw: the picture was
// interrupted, the chip emptied twice and two small compute passes run, about 105 times a picture. A page that nothing in this submission
// has used so far can as well be copied before the submission's first command, together with all others.
//
// And a write of the title marks up to 256 KB around it as changed. The menu's draws copied the same 390 KB about nine times a picture for a
// few new bytes. The hash of what was copied last tells which pages really changed; the others are only marked as valid again.
//
// G6-P325 (menu slowdown fix): in menus, the title writes sequential 2D UI quads/text into disjoint sub-ranges of the same 4 KB dynamic
// vertex page within a single submission. Tracking usage per 64-byte sub-block (r3hd_used_sub_) and retaining the staging pointer of each
// early-queued page (r3hd_early_map_) lets us verify via memcmp that no previously read 64-byte sub-block changed, and merge the newly
// written unused sub-blocks directly into the queued early staging buffer — eliminating ~59 mid-frame render-pass breaks per menu frame
// while falling back to a late copy whenever any used 64-byte sub-block is actually overwritten.
std::vector<std::pair<uint32_t, uint32_t>> VulkanSharedMemory::R3HDUploadEarly(const std::vector<std::pair<uint32_t, uint32_t>>& ranges) {
  static const bool off = [] {
    const char* v = std::getenv("R3HD_EARLY_UPLOADS");
    return v && !std::strcmp(v, "off");
  }();
  if (off) return ranges;
  std::vector<std::pair<uint32_t, uint32_t>> late;
  const uint64_t submission = command_processor_.GetCurrentSubmission();
  const auto used = [this](uint32_t page) { return r3hd_used_[page >> 6] >> (page & 63) & 1; };
  std::vector<std::pair<uint32_t, uint32_t>> changed;
  for (const auto& [first, count] : ranges) {
    MakeRangeValid(first << page_size_log2(), count << page_size_log2(), false);  // (a write from here on makes the page invalid again)
    for (uint32_t page = first; page < first + count; ++page) {
      if (R3HDSame(page)) {
        ++r3hd_same_;
      } else if (!changed.empty() && changed.back().first + changed.back().second == page) {
        ++changed.back().second;
      } else {
        changed.emplace_back(page, 1);
      }
    }
  }
  const bool subpage_ok = page_size_log2() == 12;
  for (const auto& [first, count] : changed) {
    for (uint32_t page = first, end = first + count; page < end;) {
      uint32_t stop = page + 1;
      while (stop < end && used(stop) == used(page)) ++stop;
      if (used(page)) {
        for (uint32_t p = page; p < stop; ++p) {
          uint8_t* mapping = subpage_ok ? r3hd_early_map_[p] : nullptr;
          const uint64_t sub = subpage_ok ? r3hd_used_sub_[p] : UINT64_MAX;
          if (mapping && sub != UINT64_MAX) {
            const uint8_t* src = memory().TranslatePhysical(p << 12);
            bool conflict = false;
            for (uint64_t m = sub; m; m &= m - 1) {
              const unsigned b = unsigned(__builtin_ctzll(m));
              if (std::memcmp(mapping + (b << 6), src + (b << 6), 64) != 0) {
                conflict = true;
                break;
              }
            }
            if (!conflict) {
              for (uint64_t m = ~sub; m; m &= m - 1) {
                const unsigned b = unsigned(__builtin_ctzll(m));
                std::memcpy(mapping + (b << 6), src + (b << 6), 64);
              }
              R3HDRemember(p, 1);
              ++r3hd_merged_;
              continue;
            }
          }
          if (subpage_ok) r3hd_early_map_[p] = nullptr;
          if (!late.empty() && late.back().first + late.back().second == p) {
            ++late.back().second;
          } else {
            late.emplace_back(p, 1);
          }
          ++r3hd_late_;
        }
        page = stop;
        continue;
      }
      r3hd_early_pages_ += stop - page;
      while (page < stop) {
        VkBuffer buffer;
        VkDeviceSize offset, size;
        uint8_t* mapping = upload_buffer_pool_->RequestPartial(submission, (stop - page) << page_size_log2(), size_t(1) << page_size_log2(), buffer,
                                                               offset, size);
        if (!mapping) {  // (the old way reports it)
          late.emplace_back(page, stop - page);
          break;
        }
        const uint32_t start = page << page_size_log2();
        MakeRangeValid(start, uint32_t(size), false);
        std::memcpy(mapping, memory().TranslatePhysical(start), size);
        const uint32_t pages_done = uint32_t(size >> page_size_log2());
        R3HDRemember(page, pages_done);
        if (subpage_ok) {
          for (uint32_t i = 0; i < pages_done; ++i) {
            if (!r3hd_early_map_[page + i]) r3hd_early_list_.push_back(page + i);
            r3hd_early_map_[page + i] = mapping + (size_t(i) << 12);
          }
        }
        r3hd_early_.push_back({buffer, {offset, VkDeviceSize(start), size}});
        page += pages_done;
      }
    }
  }
  return late;
}

// Before the first command of the submission is written into the command buffer.
void VulkanSharedMemory::R3HDCopyEarly(VkCommandBuffer command_buffer) {
  std::fill(r3hd_used_.begin(), r3hd_used_.end(), 0);
  for (uint32_t p : r3hd_used_pages_) r3hd_used_sub_[p] = 0;
  r3hd_used_pages_.clear();
  for (uint32_t p : r3hd_early_list_) r3hd_early_map_[p] = nullptr;
  r3hd_early_list_.clear();
  if (!r3hd_early_.empty()) {
    const auto& dfn = command_processor_.GetVulkanDevice()->functions();
    const auto barrier = [&](VkPipelineStageFlags from, VkAccessFlags written, VkPipelineStageFlags to, VkAccessFlags wanted) {
      VkMemoryBarrier b = {VK_STRUCTURE_TYPE_MEMORY_BARRIER, nullptr, written, wanted};
      dfn.vkCmdPipelineBarrier(command_buffer, from, to, 0, 1, &b, 0, nullptr, 0, nullptr);
    };
    barrier(VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_ACCESS_MEMORY_WRITE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
    for (size_t i = 0; i < r3hd_early_.size();) {
      const VkBuffer buffer = r3hd_early_[i].first;
      upload_regions_.clear();
      for (; i < r3hd_early_.size() && r3hd_early_[i].first == buffer; ++i) {
        const VkBufferCopy& next = r3hd_early_[i].second;
        if (!upload_regions_.empty()) {
          VkBufferCopy& last = upload_regions_.back();
          if (last.srcOffset + last.size == next.srcOffset && last.dstOffset + last.size == next.dstOffset) {
            last.size += next.size;
            continue;
          }
        }
        upload_regions_.push_back(next);
      }
      dfn.vkCmdCopyBuffer(command_buffer, buffer, buffer_, uint32_t(upload_regions_.size()), upload_regions_.data());
      r3hd_copies_ += upload_regions_.size();
    }
    upload_regions_.clear();
    r3hd_early_.clear();
    barrier(VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
            VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT);
  }
  if (++r3hd_submissions_ == 1000) {
    REXGPU_INFO("R3HD uploads in 1000 submissions: early={} pages in {} copies, merged={} pages, in their place={} pages, unchanged={} pages",
                r3hd_early_pages_, r3hd_copies_, r3hd_merged_, r3hd_late_, r3hd_same_);
    r3hd_same_ = r3hd_submissions_ = r3hd_early_pages_ = r3hd_copies_ = r3hd_merged_ = r3hd_late_ = 0;
  }
}
