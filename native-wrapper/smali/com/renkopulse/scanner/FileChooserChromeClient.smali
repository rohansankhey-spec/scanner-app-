.class public final Lcom/renkopulse/scanner/FileChooserChromeClient;
.super Landroid/webkit/WebChromeClient;

.field private final activity:Lcom/renkopulse/scanner/MainActivity;
.field private callback:Landroid/webkit/ValueCallback;

.method public constructor <init>(Lcom/renkopulse/scanner/MainActivity;)V
    .locals 0
    invoke-direct {p0}, Landroid/webkit/WebChromeClient;-><init>()V
    iput-object p1, p0, Lcom/renkopulse/scanner/FileChooserChromeClient;->activity:Lcom/renkopulse/scanner/MainActivity;
    return-void
.end method

.method public onShowFileChooser(Landroid/webkit/WebView;Landroid/webkit/ValueCallback;Landroid/webkit/WebChromeClient$FileChooserParams;)Z
    .locals 3
    iget-object v0, p0, Lcom/renkopulse/scanner/FileChooserChromeClient;->callback:Landroid/webkit/ValueCallback;
    if-eqz v0, :new_callback
    const/4 v1, 0x0
    invoke-interface {v0, v1}, Landroid/webkit/ValueCallback;->onReceiveValue(Ljava/lang/Object;)V
    :new_callback
    iput-object p2, p0, Lcom/renkopulse/scanner/FileChooserChromeClient;->callback:Landroid/webkit/ValueCallback;

    new-instance v0, Landroid/content/Intent;
    const-string v1, "android.intent.action.OPEN_DOCUMENT"
    invoke-direct {v0, v1}, Landroid/content/Intent;-><init>(Ljava/lang/String;)V
    const-string v1, "application/json"
    invoke-virtual {v0, v1}, Landroid/content/Intent;->setType(Ljava/lang/String;)Landroid/content/Intent;
    const-string v1, "android.intent.category.OPENABLE"
    invoke-virtual {v0, v1}, Landroid/content/Intent;->addCategory(Ljava/lang/String;)Landroid/content/Intent;
    iget-object v1, p0, Lcom/renkopulse/scanner/FileChooserChromeClient;->activity:Lcom/renkopulse/scanner/MainActivity;
    const/16 v2, 0x2a
    invoke-virtual {v1, v0, v2}, Landroid/app/Activity;->startActivityForResult(Landroid/content/Intent;I)V
    const/4 v0, 0x1
    return v0
.end method

.method public onActivityResult(IILandroid/content/Intent;)V
    .locals 4
    const/16 v0, 0x2a
    if-ne p1, v0, :done
    iget-object v0, p0, Lcom/renkopulse/scanner/FileChooserChromeClient;->callback:Landroid/webkit/ValueCallback;
    if-eqz v0, :done

    const/4 v1, 0x0
    const/4 v2, -0x1
    if-ne p2, v2, :deliver
    if-eqz p3, :deliver
    invoke-virtual {p3}, Landroid/content/Intent;->getData()Landroid/net/Uri;
    move-result-object v2
    if-eqz v2, :deliver
    const/4 v3, 0x1
    new-array v3, v3, [Landroid/net/Uri;
    const/4 v1, 0x0
    aput-object v2, v3, v1
    move-object v1, v3
    :deliver
    invoke-interface {v0, v1}, Landroid/webkit/ValueCallback;->onReceiveValue(Ljava/lang/Object;)V
    const/4 v0, 0x0
    iput-object v0, p0, Lcom/renkopulse/scanner/FileChooserChromeClient;->callback:Landroid/webkit/ValueCallback;
    :done
    return-void
.end method
