.class public Lcom/renkopulse/scanner/MainActivity;
.super Landroid/app/Activity;

.field private chromeClient:Lcom/renkopulse/scanner/FileChooserChromeClient;

.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Landroid/app/Activity;-><init>()V
    return-void
.end method

.method protected onCreate(Landroid/os/Bundle;)V
    .locals 3
    invoke-super {p0, p1}, Landroid/app/Activity;->onCreate(Landroid/os/Bundle;)V

    new-instance v0, Landroid/webkit/WebView;
    invoke-direct {v0, p0}, Landroid/webkit/WebView;-><init>(Landroid/content/Context;)V

    invoke-virtual {v0}, Landroid/webkit/WebView;->getSettings()Landroid/webkit/WebSettings;
    move-result-object v1
    const/4 v2, 0x1
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setJavaScriptEnabled(Z)V
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setDomStorageEnabled(Z)V
    invoke-virtual {v1, v2}, Landroid/webkit/WebSettings;->setAllowFileAccess(Z)V

    new-instance v1, Lcom/renkopulse/scanner/FileChooserChromeClient;
    invoke-direct {v1, p0}, Lcom/renkopulse/scanner/FileChooserChromeClient;-><init>(Lcom/renkopulse/scanner/MainActivity;)V
    iput-object v1, p0, Lcom/renkopulse/scanner/MainActivity;->chromeClient:Lcom/renkopulse/scanner/FileChooserChromeClient;
    invoke-virtual {v0, v1}, Landroid/webkit/WebView;->setWebChromeClient(Landroid/webkit/WebChromeClient;)V

    invoke-virtual {p0, v0}, Landroid/app/Activity;->setContentView(Landroid/view/View;)V
    const-string v1, "file:///android_asset/public/index.html"
    invoke-virtual {v0, v1}, Landroid/webkit/WebView;->loadUrl(Ljava/lang/String;)V
    return-void
.end method

.method protected onActivityResult(IILandroid/content/Intent;)V
    .locals 1
    invoke-super {p0, p1, p2, p3}, Landroid/app/Activity;->onActivityResult(IILandroid/content/Intent;)V
    iget-object v0, p0, Lcom/renkopulse/scanner/MainActivity;->chromeClient:Lcom/renkopulse/scanner/FileChooserChromeClient;
    if-eqz v0, :done
    invoke-virtual {v0, p1, p2, p3}, Lcom/renkopulse/scanner/FileChooserChromeClient;->onActivityResult(IILandroid/content/Intent;)V
    :done
    return-void
.end method
