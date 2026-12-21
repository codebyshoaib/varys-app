// saver_loader.m — CI's macOS job only (#63): load Varys.saver as macOS's legacyScreenSaver would, start its view
// in a window for a while, then stop it; again with macOS's "willstop" notice instead of stopAnimation. It checks the
// view holds a web view while running and drops it when told to stop. tests/macos/saver_ci.sh then checks the
// dashboard was asked for /lock/frame.svg.
//   clang -fobjc-arc -framework Cocoa -framework ScreenSaver -o saver_loader saver_loader.m
//   saver_loader ~/Library/Screen\ Savers/Varys.saver 20
#import <Cocoa/Cocoa.h>
#import <ScreenSaver/ScreenSaver.h>

static void run(double seconds) { [[NSRunLoop mainRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]]; }

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc < 3) { fprintf(stderr, "usage: saver_loader <Varys.saver> <seconds>\n"); return 2; }
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        NSBundle *bundle = [NSBundle bundleWithPath:[NSString stringWithUTF8String:argv[1]]];
        NSError *error = nil;
        if (!bundle || ![bundle loadAndReturnError:&error]) { fprintf(stderr, "can't load it: %s\n", error.description.UTF8String); return 1; }
        Class cls = [bundle principalClass];
        if (![cls isSubclassOfClass:[ScreenSaverView class]]) { fprintf(stderr, "its principal class isn't a ScreenSaverView\n"); return 1; }
        NSRect frame = NSMakeRect(0, 0, 1512, 982);
        NSWindow *window = [[NSWindow alloc] initWithContentRect:frame styleMask:NSWindowStyleMaskBorderless backing:NSBackingStoreBuffered defer:NO];
        ScreenSaverView *view = [[cls alloc] initWithFrame:frame isPreview:NO];
        if (!view) { fprintf(stderr, "the view didn't start\n"); return 1; }
        window.contentView = view;
        [window orderFrontRegardless];
        [view startAnimation];
        run(atof(argv[2]));
        if (view.subviews.count != 1) { fprintf(stderr, "running, but no web view (%lu subviews)\n", (unsigned long)view.subviews.count); return 1; }
        [view stopAnimation];
        if (view.subviews.count) { fprintf(stderr, "the web view is still there after stopAnimation\n"); return 1; }
        [view startAnimation];  // macOS sometimes never calls stopAnimation (Sonoma to Tahoe): its willstop notice must do
        run(3);
        [[NSDistributedNotificationCenter defaultCenter] postNotificationName:@"com.apple.screensaver.willstop" object:nil userInfo:nil
                                                           deliverImmediately:YES];
        run(3);
        if (view.subviews.count) { fprintf(stderr, "the web view is still there after com.apple.screensaver.willstop\n"); return 1; }
        printf("%s: %s ran %s s, dropped its web view on stopAnimation and on willstop\n", argv[1], NSStringFromClass(cls).UTF8String, argv[2]);
    }
    return 0;
}
