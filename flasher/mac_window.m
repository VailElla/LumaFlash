// Native shell for the loopback Studio service. No browser profiles or remote pages.
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>

typedef int (*BusyCheck)(void);

@interface StudioWindow : NSObject <NSApplicationDelegate, NSWindowDelegate,
    WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate>
@property(nonatomic, strong) NSWindow *window;
@property(nonatomic, strong) WKWebView *view;
@property(nonatomic, strong) NSURL *home;
@property(nonatomic) BusyCheck busy;
@end

static NSDictionary *catalog;
static BOOL english;

static NSString *T(NSString *text) {
    return english ? (catalog[text] ?: text) : text;
}

const char *systemLanguage(void) {
    static NSString *language;
    language = NSLocale.preferredLanguages.firstObject ?: @"";
    return language.UTF8String;
}

@implementation StudioWindow
- (void)present {
    [NSApp unhide:nil];
    [self.window deminiaturize:nil];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
}

- (void)installMenus {
    NSMenu *bar = [NSMenu new];
    NSMenu *app = [[NSMenu alloc] initWithTitle:@"LumaFlash"];
    [bar addItemWithTitle:@"" action:nil keyEquivalent:@""].submenu = app;
    [app addItemWithTitle:T(@"隐藏 LumaFlash") action:@selector(hide:) keyEquivalent:@"h"];
    [app addItemWithTitle:T(@"退出 LumaFlash") action:@selector(terminate:) keyEquivalent:@"q"];
    NSMenu *edit = [[NSMenu alloc] initWithTitle:T(@"编辑")];
    [bar addItemWithTitle:T(@"编辑") action:nil keyEquivalent:@""].submenu = edit;
    [edit addItemWithTitle:T(@"撤销") action:@selector(undo:) keyEquivalent:@"z"];
    [edit addItemWithTitle:T(@"剪切") action:@selector(cut:) keyEquivalent:@"x"];
    [edit addItemWithTitle:T(@"拷贝") action:@selector(copy:) keyEquivalent:@"c"];
    [edit addItemWithTitle:T(@"粘贴") action:@selector(paste:) keyEquivalent:@"v"];
    [edit addItemWithTitle:T(@"全选") action:@selector(selectAll:) keyEquivalent:@"a"];
    NSMenu *window = [[NSMenu alloc] initWithTitle:T(@"窗口")];
    [bar addItemWithTitle:T(@"窗口") action:nil keyEquivalent:@""].submenu = window;
    [window addItemWithTitle:T(@"最小化") action:@selector(performMiniaturize:) keyEquivalent:@"m"];
    [window addItemWithTitle:T(@"关闭") action:@selector(performClose:) keyEquivalent:@"w"];
    NSApp.mainMenu = bar;

}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    [self installMenus];
    NSRect screen = NSScreen.mainScreen.visibleFrame;
    NSRect rect = NSMakeRect(0, 0, MIN(1280, screen.size.width - 36), MIN(860, screen.size.height - 64));
    self.window = [[NSWindow alloc] initWithContentRect:rect styleMask:
        NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable |
        NSWindowStyleMaskResizable backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"LumaFlash";
    self.window.releasedWhenClosed = NO;
    self.window.delegate = self;
    self.window.collectionBehavior = NSWindowCollectionBehaviorMoveToActiveSpace;
    self.window.contentMinSize = NSMakeSize(400, 400);
    self.view = [[WKWebView alloc] initWithFrame:rect configuration:[WKWebViewConfiguration new]];
    self.view.navigationDelegate = self;
    self.view.UIDelegate = self;
    self.window.contentView = self.view;
    [self.window center];
    [self present];
    [self.view loadRequest:[NSURLRequest requestWithURL:self.home]];
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)visible {
    [self present];
    return NO;
}

- (BOOL)canQuit {
    if (!self.busy()) return YES;
    [self present];
    NSAlert *alert = [NSAlert new];
    alert.messageText = T(@"任务还在进行，请等待完成后再退出。");
    [alert addButtonWithTitle:T(@"确认")];
    [alert runModal];
    return NO;
}

- (BOOL)windowShouldClose:(NSWindow *)sender { return [self canQuit]; }
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender { return YES; }
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    return [self canQuit] ? NSTerminateNow : NSTerminateCancel;
}

- (void)webView:(WKWebView *)view runOpenPanelWithParameters:(WKOpenPanelParameters *)params
    initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))done {
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.prompt = T(@"打开");
    panel.allowsMultipleSelection = params.allowsMultipleSelection;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse code) {
        done(code == NSModalResponseOK ? panel.URLs : nil);
    }];
}

- (void)webView:(WKWebView *)view decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))decide {
    NSURL *url = action.request.URL;
    BOOL local = [url.scheme isEqual:self.home.scheme] && [url.host isEqual:self.home.host]
        && [url.port isEqual:self.home.port];
    if (action.shouldPerformDownload && (local || [url.scheme isEqual:@"blob"]))
        decide(WKNavigationActionPolicyDownload);
    else decide(local ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}

- (void)webView:(WKWebView *)view navigationAction:(WKNavigationAction *)action
    didBecomeDownload:(WKDownload *)download { download.delegate = self; }

- (void)download:(WKDownload *)download decideDestinationUsingResponse:(NSURLResponse *)response
    suggestedFilename:(NSString *)filename completionHandler:(void (^)(NSURL *))done {
    NSSavePanel *panel = [NSSavePanel savePanel];
    panel.prompt = T(@"保存");
    panel.nameFieldStringValue = filename.lastPathComponent;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse code) {
        done(code == NSModalResponseOK ? panel.URL : nil);
    }];
}

- (void)download:(WKDownload *)download didFailWithError:(NSError *)error resumeData:(NSData *)data {
    if (error.code != NSURLErrorCancelled) [NSApp presentError:error];
}

- (void)retry:(NSString *)reason {
    NSAlert *alert = [NSAlert new];
    alert.messageText = T(@"LumaFlash 页面暂时不可用");
    alert.informativeText = reason;
    [alert addButtonWithTitle:T(@"重新载入")];
    [alert addButtonWithTitle:T(@"取消")];
    if ([alert runModal] == NSAlertFirstButtonReturn)
        [self.view loadRequest:[NSURLRequest requestWithURL:self.home]];
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)view {
    [self retry:T(@"页面进程已退出。重新载入会返回首页。")];
}
- (void)webView:(WKWebView *)view didFailProvisionalNavigation:(WKNavigation *)nav withError:(NSError *)error {
    if (error.code != NSURLErrorCancelled) [self retry:error.localizedDescription];
}
@end

void changeLanguage(int useEnglish) {
    dispatch_async(dispatch_get_main_queue(), ^{
        english = useEnglish;
        [(StudioWindow *)NSApp.delegate installMenus];
    });
}

void runStudio(const char *url, BusyCheck busy, const char *messages, int useEnglish) {
    @autoreleasepool {
        NSData *data = [NSData dataWithContentsOfFile:[NSString stringWithUTF8String:messages]];
        if (data) catalog = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
        english = useEnglish;
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        __attribute__((objc_precise_lifetime)) StudioWindow *controller = [StudioWindow new];
        controller.home = [NSURL URLWithString:[NSString stringWithUTF8String:url]];
        controller.busy = busy;
        app.delegate = controller;
        [app run];
        app.delegate = nil;
    }
}
