package r3hd.port;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.List;

/** A folder that the person chose, on the phone, a memory card or elsewhere. Paths are below it, with "/" between the names. */
interface Place {
    long NONE = -1, FOLDER = -2;

    /** Bytes of a file, or NONE or FOLDER. */
    long size(String path) throws IOException;

    /** Names in a folder; empty when it is not there. */
    List<String> names(String folder) throws IOException;

    InputStream read(String path) throws IOException;

    /** A new or emptied file; the folders above it are made. Closing it writes everything to the card. */
    OutputStream write(String path) throws IOException;

    /** In the same folder; the new name must not be in use. */
    void rename(String path, String name) throws IOException;

    /** A file, or a folder with everything in it. */
    void delete(String path) throws IOException;

    /** Free bytes, or NONE when the place does not say. */
    long free() throws IOException;
}
