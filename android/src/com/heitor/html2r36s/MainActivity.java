package com.heitor.html2r36s;

import android.Manifest;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.ViewGroup;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.MimeTypeMap;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

/**
 * HTML2R36S para Android: WebView em tela cheia com a versao mobile
 * (assets/mobile.html, copia de mobile/HTML2R36S-mobile.html).
 *
 * Ponte JS exposta como {@code AndroidBridge}:
 *   AndroidBridge.saveBase64(filename, base64) -> boolean
 *       Salva o conteudo (base64 puro ou data: URL) em Downloads e mostra
 *       um toast de confirmacao/erro. E o caminho que o template mobile
 *       deve usar no Android, ja que download de blob: nao funciona na
 *       WebView.
 *   AndroidBridge.beginSave(filename) / appendBase64(chunk) /
 *   finishSave() / cancelSave()
 *       Alternativa em pedacos para arquivos grandes, evitando uma string
 *       base64 gigante de uma vez. finishSave() grava em Downloads.
 *   AndroidBridge.isAndroid() -> true (deteccao simples no template)
 */
public class MainActivity extends Activity {

    private static final int REQ_FILE_CHOOSER = 1001;
    private static final int REQ_WRITE_STORAGE = 1002;

    private WebView webView;
    private ValueCallback<Uri[]> filePathCallback;

    // Salvamento adiado enquanto pedimos WRITE_EXTERNAL_STORAGE (Android <= 9).
    private String pendingFilename;
    private byte[] pendingData;
    private File pendingTempFile;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        webView = new WebView(this);
        webView.setLayoutParams(new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(webView);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        // A pagina e local (android_asset); o fallback de download do
        // runtime quixjs precisa de rede, dai a permissao INTERNET.
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);

        webView.addJavascriptInterface(new AndroidBridge(), "AndroidBridge");
        webView.setWebViewClient(new WebViewClient());
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view,
                                             ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                }
                filePathCallback = callback;

                Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("*/*");
                String[] accept = params.getAcceptTypes();
                if (accept != null && accept.length > 0
                        && !(accept.length == 1 && accept[0].isEmpty())) {
                    // ACTION_OPEN_DOCUMENT aceita MIME types; extensoes como
                    // ".zip" nao sao MIME validos e sao ignoradas aqui,
                    // mantendo "*/*" se nao sobrar nenhum tipo utilizavel.
                    java.util.List<String> mimes = new java.util.ArrayList<>();
                    for (String a : accept) {
                        if (a != null && a.contains("/")) {
                            mimes.add(a.trim());
                        }
                    }
                    if (!mimes.isEmpty()) {
                        intent.setType(mimes.get(0));
                        if (mimes.size() > 1) {
                            intent.putExtra(Intent.EXTRA_MIME_TYPES,
                                    mimes.toArray(new String[0]));
                        }
                    }
                }
                if (params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                    intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                }
                try {
                    startActivityForResult(intent, REQ_FILE_CHOOSER);
                } catch (Exception e) {
                    filePathCallback = null;
                    toast("Nenhum seletor de arquivos disponivel");
                    return false;
                }
                return true;
            }
        });

        // Downloads http(s) comuns (ex.: fallback do runtime) vao para o
        // DownloadManager. Downloads blob: NAO passam por aqui: o template
        // deve usar AndroidBridge.saveBase64 nesse caso.
        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent,
                                        String contentDisposition,
                                        String mimeType, long contentLength) {
                if (url == null || !(url.startsWith("http://")
                        || url.startsWith("https://"))) {
                    return;
                }
                String filename = android.webkit.URLUtil.guessFileName(
                        url, contentDisposition, mimeType);
                DownloadManager.Request request =
                        new DownloadManager.Request(Uri.parse(url));
                request.setMimeType(mimeType);
                request.setNotificationVisibility(
                        DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                request.setDestinationInExternalPublicDir(
                        Environment.DIRECTORY_DOWNLOADS, filename);
                DownloadManager dm = (DownloadManager)
                        getSystemService(DOWNLOAD_SERVICE);
                if (dm != null) {
                    dm.enqueue(request);
                    toast("Baixando " + filename + "...");
                }
            }
        });

        if (savedInstanceState == null) {
            webView.loadUrl("file:///android_asset/mobile.html");
        } else {
            webView.restoreState(savedInstanceState);
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (webView != null) {
            webView.saveState(outState);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_FILE_CHOOSER) {
            if (filePathCallback == null) {
                return;
            }
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    int count = data.getClipData().getItemCount();
                    results = new Uri[count];
                    for (int i = 0; i < count; i++) {
                        results[i] = data.getClipData().getItemAt(i).getUri();
                    }
                } else if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
            }
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode,
                                           String[] permissions,
                                           int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQ_WRITE_STORAGE) {
            return;
        }
        boolean granted = grantResults.length > 0
                && grantResults[0] == PackageManager.PERMISSION_GRANTED;
        String filename = pendingFilename;
        byte[] data = pendingData;
        File temp = pendingTempFile;
        pendingFilename = null;
        pendingData = null;
        pendingTempFile = null;
        if (filename == null) {
            return;
        }
        // Sem a permissao, saveToDownloads cai para a pasta do app.
        boolean ok = (temp != null)
                ? saveFileToDownloads(filename, temp)
                : saveBytesToDownloads(filename, data);
        reportSave(filename, ok, granted);
        if (temp != null) {
            //noinspection ResultOfMethodCallIgnored
            temp.delete();
        }
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    // ------------------------------------------------------------------
    // Salvamento em Downloads
    // ------------------------------------------------------------------

    private void toast(final String msg) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                Toast.makeText(MainActivity.this, msg,
                        Toast.LENGTH_LONG).show();
            }
        });
    }

    private void reportSave(String filename, boolean ok, boolean publicDir) {
        if (ok) {
            toast(publicDir
                    ? "Salvo em Downloads: " + filename
                    : "Salvo na pasta do app (Downloads/HTML2R36S): " + filename);
        } else {
            toast("Erro ao salvar " + filename);
        }
    }

    private static String sanitizeFilename(String name) {
        if (name == null || name.trim().isEmpty()) {
            return "html2r36s-port.zip";
        }
        String clean = name.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_").trim();
        return clean.isEmpty() ? "html2r36s-port.zip" : clean;
    }

    private static String mimeFor(String filename) {
        String ext = "";
        int dot = filename.lastIndexOf('.');
        if (dot >= 0 && dot < filename.length() - 1) {
            ext = filename.substring(dot + 1).toLowerCase(java.util.Locale.US);
        }
        if ("zip".equals(ext)) {
            return "application/zip";
        }
        String mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
        return mime != null ? mime : "application/octet-stream";
    }

    /**
     * Grava bytes em Downloads. Android 10+: MediaStore (sem permissao).
     * Android 8/9: pasta publica de Downloads se houver permissao de
     * escrita; senao pasta externa do app. Retorna true em caso de sucesso.
     * O chamador e responsavel pelo toast (reportSave), exceto no caminho
     * adiado por permissao.
     */
    private boolean saveBytesToDownloads(String filename, byte[] data) {
        if (data == null) {
            return false;
        }
        try {
            OutputStream out = openDownloadsStream(filename);
            if (out == null) {
                return false;
            }
            try {
                out.write(data);
                out.flush();
            } finally {
                out.close();
            }
            finishDownloadsStream();
            return true;
        } catch (Exception e) {
            cancelDownloadsStream();
            return false;
        }
    }

    private boolean saveFileToDownloads(String filename, File source) {
        try {
            InputStream in = new FileInputStream(source);
            try {
                OutputStream out = openDownloadsStream(filename);
                if (out == null) {
                    return false;
                }
                try {
                    byte[] buf = new byte[64 * 1024];
                    int n;
                    while ((n = in.read(buf)) > 0) {
                        out.write(buf, 0, n);
                    }
                    out.flush();
                } finally {
                    out.close();
                }
            } finally {
                in.close();
            }
            finishDownloadsStream();
            return true;
        } catch (Exception e) {
            cancelDownloadsStream();
            return false;
        }
    }

    // Estado da entrada MediaStore em andamento (Android 10+).
    private Uri pendingMediaUri;

    private OutputStream openDownloadsStream(String filename) throws IOException {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ContentResolver resolver = getContentResolver();
            ContentValues values = new ContentValues();
            values.put(MediaStore.Downloads.DISPLAY_NAME, filename);
            values.put(MediaStore.Downloads.MIME_TYPE, mimeFor(filename));
            values.put(MediaStore.Downloads.RELATIVE_PATH,
                    Environment.DIRECTORY_DOWNLOADS);
            values.put(MediaStore.Downloads.IS_PENDING, 1);
            Uri uri = resolver.insert(
                    MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
            if (uri == null) {
                return null;
            }
            pendingMediaUri = uri;
            OutputStream out = resolver.openOutputStream(uri);
            if (out == null) {
                cancelDownloadsStream();
            }
            return out;
        }
        File dir;
        if (checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE)
                == PackageManager.PERMISSION_GRANTED) {
            dir = Environment.getExternalStoragePublicDirectory(
                    Environment.DIRECTORY_DOWNLOADS);
        } else {
            dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
            if (dir == null) {
                dir = getFilesDir();
            }
        }
        //noinspection ResultOfMethodCallIgnored
        dir.mkdirs();
        File target = new File(dir, filename);
        int suffix = 1;
        while (target.exists()) {
            int dot = filename.lastIndexOf('.');
            String renamed = (dot > 0)
                    ? filename.substring(0, dot) + " (" + suffix + ")"
                            + filename.substring(dot)
                    : filename + " (" + suffix + ")";
            target = new File(dir, renamed);
            suffix++;
        }
        return new FileOutputStream(target);
    }

    private void finishDownloadsStream() {
        if (pendingMediaUri != null
                && Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ContentValues values = new ContentValues();
            values.put(MediaStore.Downloads.IS_PENDING, 0);
            getContentResolver().update(pendingMediaUri, values, null, null);
        }
        pendingMediaUri = null;
    }

    private void cancelDownloadsStream() {
        if (pendingMediaUri != null) {
            try {
                getContentResolver().delete(pendingMediaUri, null, null);
            } catch (Exception ignored) {
                // entrada pendente expira sozinha
            }
            pendingMediaUri = null;
        }
    }

    private boolean needsStoragePermission() {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.Q
                && checkSelfPermission(
                        Manifest.permission.WRITE_EXTERNAL_STORAGE)
                        != PackageManager.PERMISSION_GRANTED;
    }

    // ------------------------------------------------------------------
    // Ponte JavaScript: window.AndroidBridge
    // ------------------------------------------------------------------

    public class AndroidBridge {

        private File chunkTempFile;
        private FileOutputStream chunkOut;
        private String chunkFilename;

        @JavascriptInterface
        public boolean isAndroid() {
            return true;
        }

        /**
         * Salva base64 (puro ou data: URL) em Downloads.
         * Retorna true se gravou (ou se esta aguardando a permissao de
         * armazenamento no Android 8/9, caso em que o toast final confirma).
         */
        @JavascriptInterface
        public boolean saveBase64(String filename, String base64) {
            final String name = sanitizeFilename(filename);
            final byte[] data;
            try {
                String payload = base64 == null ? "" : base64.trim();
                int comma = payload.indexOf(',');
                if (payload.startsWith("data:") && comma >= 0) {
                    payload = payload.substring(comma + 1);
                }
                data = Base64.decode(payload, Base64.DEFAULT);
            } catch (Exception e) {
                toast("Erro ao salvar " + name + ": base64 invalido");
                return false;
            }
            if (needsStoragePermission()) {
                pendingFilename = name;
                pendingData = data;
                pendingTempFile = null;
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        requestPermissions(new String[]{
                                Manifest.permission.WRITE_EXTERNAL_STORAGE},
                                REQ_WRITE_STORAGE);
                    }
                });
                return true;
            }
            boolean ok = saveBytesToDownloads(name, data);
            reportSave(name, ok, true);
            return ok;
        }

        /** Inicia um salvamento em pedacos (arquivos grandes). */
        @JavascriptInterface
        public boolean beginSave(String filename) {
            cancelSave();
            chunkFilename = sanitizeFilename(filename);
            try {
                chunkTempFile = File.createTempFile(
                        "html2r36s-", ".part", getCacheDir());
                chunkOut = new FileOutputStream(chunkTempFile);
                return true;
            } catch (IOException e) {
                chunkTempFile = null;
                chunkOut = null;
                return false;
            }
        }

        @JavascriptInterface
        public boolean appendBase64(String chunk) {
            if (chunkOut == null || chunk == null) {
                return false;
            }
            try {
                chunkOut.write(Base64.decode(chunk, Base64.DEFAULT));
                return true;
            } catch (Exception e) {
                return false;
            }
        }

        /** Fecha o salvamento em pedacos e grava em Downloads. */
        @JavascriptInterface
        public boolean finishSave() {
            if (chunkOut == null || chunkTempFile == null) {
                return false;
            }
            final String name = chunkFilename;
            final File temp = chunkTempFile;
            try {
                chunkOut.flush();
                chunkOut.close();
            } catch (IOException e) {
                cancelSave();
                toast("Erro ao salvar " + name);
                return false;
            }
            chunkOut = null;
            chunkTempFile = null;
            chunkFilename = null;
            if (needsStoragePermission()) {
                pendingFilename = name;
                pendingData = null;
                pendingTempFile = temp;
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        requestPermissions(new String[]{
                                Manifest.permission.WRITE_EXTERNAL_STORAGE},
                                REQ_WRITE_STORAGE);
                    }
                });
                return true;
            }
            boolean ok = saveFileToDownloads(name, temp);
            //noinspection ResultOfMethodCallIgnored
            temp.delete();
            reportSave(name, ok, true);
            return ok;
        }

        @JavascriptInterface
        public void cancelSave() {
            if (chunkOut != null) {
                try {
                    chunkOut.close();
                } catch (IOException ignored) {
                    // nada a fazer
                }
                chunkOut = null;
            }
            if (chunkTempFile != null) {
                //noinspection ResultOfMethodCallIgnored
                chunkTempFile.delete();
                chunkTempFile = null;
            }
            chunkFilename = null;
        }
    }
}
