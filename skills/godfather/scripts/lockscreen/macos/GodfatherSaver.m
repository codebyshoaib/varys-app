// GodfatherSaver.m: Varys's screen saver for macOS (#63).
//
// macOS lets no app draw on its lock screen. A screen saver with "Require password after screen saver begins:
// Immediately" is what a locked Mac shows, so this is one: a web view, full screen and taking no input, of the
// dashboard's /lock/saver.html (GodfatherURL in Info.plist, http://127.0.0.1:<UI_PORT>/…). That page draws a backdrop,
// a clock and #52's picture of the queue, which the dashboard draws only while you're away. Everything else lives in
// Python and HTML; this file only shows the page:
//
//   - the dashboard doesn't answer (stopped, or not up yet): the bundle's own copy of the page, offline.html, loaded
//     as if from the dashboard's address. It says so, and loads the real page once the dashboard answers (every 30 s).
//   - System Settings' thumbnail (isPreview, and small: macOS sometimes gets isPreview wrong) adds ?preview=1.
//   - macOS says it is stopping (com.apple.screensaver.willstop) or stops the animation: the web view is dropped, so a
//     screen saver macOS fails to stop (Sonoma to Tahoe) costs nothing.
//   - clicks and keys never reach the page: they go to macOS, which stops the screen saver and asks for the password.
//
// Built on the Mac by setup.sh (LOCKSCREEN=on) with the Command Line Tools:
//   clang -bundle -fobjc-arc -arch arm64 -arch x86_64 -framework ScreenSaver -framework WebKit -framework Cocoa
// then signed ad hoc (codesign --sign -) and installed as ~/Library/Screen Savers/Varys.saver.

#import <Cocoa/Cocoa.h>
#import <ScreenSaver/ScreenSaver.h>
#import <WebKit/WebKit.h>

static NSString *const kWillStop = @"com.apple.screensaver.willstop";

// A web view that takes no input: no hit testing, never the first responder.
@interface GodfatherSaverWebView : WKWebView
@end

@implementation GodfatherSaverWebView
- (NSView *)hitTest:(NSPoint)point { return nil; }
- (BOOL)acceptsFirstResponder { return NO; }
@end

@interface GodfatherSaverView : ScreenSaverView <WKNavigationDelegate>
@property (nonatomic, strong) GodfatherSaverWebView *web;
@property (nonatomic, strong) NSURL *pageURL;
@end

@implementation GodfatherSaverView

- (instancetype)initWithFrame:(NSRect)frame isPreview:(BOOL)isPreview {
    self = [super initWithFrame:frame isPreview:isPreview];
    if (self) {
        self.animationTimeInterval = 60.0;  // nothing to animate here: the page keeps its own time
        NSString *url = [[NSBundle bundleForClass:[self class]] objectForInfoDictionaryKey:@"GodfatherURL"];
        if (![url isKindOfClass:[NSString class]] || url.length == 0) url = @"http://127.0.0.1:8775/lock/saver.html";
        if (isPreview && NSWidth(frame) < 800) url = [url stringByAppendingString:@"?preview=1"];
        self.pageURL = [NSURL URLWithString:url];
        [[NSDistributedNotificationCenter defaultCenter] addObserver:self selector:@selector(willStop:) name:kWillStop object:nil];
    }
    return self;
}

- (void)dealloc {
    [[NSDistributedNotificationCenter defaultCenter] removeObserver:self];
}

- (BOOL)hasConfigureSheet { return NO; }
- (NSWindow *)configureSheet { return nil; }
- (BOOL)isOpaque { return YES; }

- (void)drawRect:(NSRect)rect {
    [[NSColor blackColor] setFill];
    NSRectFill(rect);
}

- (void)startAnimation {
    [super startAnimation];
    [self load];
}

- (void)stopAnimation {
    [self drop];
    [super stopAnimation];
}

- (void)willStop:(NSNotification *)note {
    dispatch_async(dispatch_get_main_queue(), ^{ [self drop]; });
}

- (void)load {
    if (self.web || !self.pageURL) return;
    WKWebViewConfiguration *conf = [[WKWebViewConfiguration alloc] init];
    conf.websiteDataStore = [WKWebsiteDataStore nonPersistentDataStore];  // nothing kept on disk
    conf.suppressesIncrementalRendering = YES;
    GodfatherSaverWebView *web = [[GodfatherSaverWebView alloc] initWithFrame:self.bounds configuration:conf];
    web.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    @try {
        [web setValue:@NO forKey:@"drawsBackground"];  // black until the page paints its backdrop, never white
    } @catch (NSException *__unused e) {
    }
    web.navigationDelegate = self;
    [self addSubview:web];
    self.web = web;
    [web loadRequest:[NSURLRequest requestWithURL:self.pageURL cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:10]];
}

- (void)drop {
    if (!self.web) return;
    self.web.navigationDelegate = nil;
    [self.web stopLoading];
    [self.web removeFromSuperview];
    self.web = nil;
}

// The page's own copy, as if it came from the dashboard's address: same origin, so it can ask the dashboard again.
- (void)showOffline:(NSString *)why {
    NSLog(@"Varys screen saver: the dashboard isn't answering (%@): the offline page", why);
    NSURL *file = [[NSBundle bundleForClass:[self class]] URLForResource:@"offline" withExtension:@"html"];
    NSString *html = file ? [NSString stringWithContentsOfURL:file encoding:NSUTF8StringEncoding error:NULL] : nil;
    [self.web loadHTMLString:(html ?: @"<body style=\"background:#07080a\"></body>") baseURL:self.pageURL];
}

- (BOOL)ours:(NSURL *)url {
    if ([url.scheme isEqualToString:@"about"]) return YES;
    return [url.scheme isEqualToString:self.pageURL.scheme] && [url.host isEqualToString:self.pageURL.host] &&
           ((url.port == nil && self.pageURL.port == nil) || [url.port isEqual:self.pageURL.port]);
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))decisionHandler {
    // the dashboard's page and its offline copy only; there is nothing to follow anywhere else
    decisionHandler([self ours:action.request.URL] ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationResponse:(WKNavigationResponse *)response
    decisionHandler:(void (^)(WKNavigationResponsePolicy))decisionHandler {
    if (response.forMainFrame && [response.response isKindOfClass:[NSHTTPURLResponse class]] &&
        ((NSHTTPURLResponse *)response.response).statusCode != 200) {
        decisionHandler(WKNavigationResponsePolicyCancel);
        [self showOffline:[NSString stringWithFormat:@"HTTP %ld", (long)((NSHTTPURLResponse *)response.response).statusCode]];
        return;
    }
    decisionHandler(WKNavigationResponsePolicyAllow);
}

- (void)failed:(NSError *)error {
    if ([error.domain isEqualToString:NSURLErrorDomain] && error.code == NSURLErrorCancelled) return;  // replaced by a newer load
    if ([error.domain isEqualToString:@"WebKitErrorDomain"] && error.code == 102) return;  // our own cancel above
    [self showOffline:error.localizedDescription];
}

- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self failed:error];
}

- (void)webView:(WKWebView *)webView didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self failed:error];
}

- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
    [self showOffline:@"the web content process ended"];  // it asks the dashboard again within 30 s
}

@end
