package org.electrum.share;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Platurum (BR-767): reads out a copy of a file that the person hands to another app with "Share" (a log, the package
 * of the channel backup). The app makes the copy and its address (electrum/gui/qml/qeapp.py, _copy_for_sharing); the
 * file in Downloads is never handed over, so the app that got the address may delete or replace that one.
 *
 * content://(package).sharedfile/(32 hex digits)/(name) is cache/shared/copies/(32 hex digits)/(name), and no other address
 * is a file. Declared by contrib/android/p4a_hook.py: not exported, so Android lets in only an app that was granted the
 * very address, and only to read; in a process of its own, because Android ends an app that is reading a file of a
 * provider whose process ends: closing the wallet must not end the app the file was given to. Python does not run
 * there, and nothing here needs it.
 */
public final class SharedFile extends ContentProvider {
    private static final Pattern ADDRESS =
            Pattern.compile("/([0-9a-f]{32})/([A-Za-z0-9_-][A-Za-z0-9._-]{0,119})");

    @Override
    public boolean onCreate() {
        return true;
    }

    /** The copy at this address. Matched as it is written, so that nothing encoded (a slash, dots) gets through. */
    private File fileOf(Uri uri) throws FileNotFoundException {
        String path = uri.getEncodedPath();
        Matcher m = ADDRESS.matcher(path == null ? "" : path);
        if (m.matches()) {
            try {
                File copies = new File(getContext().getCacheDir(), "shared/copies").getCanonicalFile();
                File file = new File(new File(copies, m.group(1)), m.group(2));
                if (file.getCanonicalFile().equals(file) && file.isFile())
                    return file;
            } catch (IOException e) {
                // no such file
            }
        }
        throw new FileNotFoundException("no shared file at this address");
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode))
            throw new FileNotFoundException("a shared file can only be read");
        return ParcelFileDescriptor.open(fileOf(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    /** The name and the size of the copy. Other columns are left out: the system's own "Share" window asks for some. */
    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] args, String order) {
        File file;
        try {
            file = fileOf(uri);
        } catch (FileNotFoundException e) {
            return null;
        }
        String[] asked = projection != null ? projection
                : new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        List<String> columns = new ArrayList<String>();
        List<Object> row = new ArrayList<Object>();
        for (String column : asked) {
            if (OpenableColumns.DISPLAY_NAME.equals(column))
                row.add(file.getName());
            else if (OpenableColumns.SIZE.equals(column))
                row.add(file.length());
            else
                continue;
            columns.add(column);
        }
        MatrixCursor cursor = new MatrixCursor(columns.toArray(new String[0]), 1);
        cursor.addRow(row);
        return cursor;
    }

    @Override
    public String getType(Uri uri) {
        return "text/plain";
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] args) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] args) {
        return 0;
    }
}
