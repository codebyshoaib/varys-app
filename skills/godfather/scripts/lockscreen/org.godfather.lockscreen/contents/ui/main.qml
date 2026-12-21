/*
    Varys on the lock screen (#52): your wallpaper, and over it a picture of the queue that the dashboard
    (godfather-ui) redraws every 30 s while the PC is locked. Read-only: nothing here takes a click, a key or focus,
    and nothing loads from the network (the greeter refuses that anyway). When the picture is missing or more than
    120 s old (the dashboard stopped, the PC just booted) only your wallpaper shows, as it did before.

    Every 15 s: look at the picture's file (its age, from FolderListModel's fileModified), load it into the hidden one
    of two images when it changed, and show that one once it is ready, so a new frame never flickers.
*/
import QtQuick
import Qt.labs.folderlistmodel
import org.kde.plasma.plasmoid

WallpaperItem {
    id: root

    readonly property string framePath: String(root.configuration.FramePath || "")
    readonly property string frameDir: framePath.substring(0, framePath.lastIndexOf("/"))
    readonly property string frameName: framePath.substring(framePath.lastIndexOf("/") + 1)
    readonly property string fallback: String(root.configuration.FallbackImage || "")
    readonly property int staleMs: 120 * 1000
    property bool fresh: false      // a picture under 120 s old is on disk
    property real stamp: 0          // the shown picture's file time (ms): a picture is loaded only when it changed
    property int front: 0           // which image shows; the other loads the next picture unseen
    readonly property bool showing: fresh && (front === 0 ? frameA : frameB).status === Image.Ready

    function fileUrl(p) { return p.indexOf("://") > 0 ? p : "file://" + p }

    function check() {
        if (!framePath || folder.status !== FolderListModel.Ready || folder.count === 0) {
            fresh = false
            return
        }
        const m = folder.get(0, "fileModified")
        const t = m ? m.getTime() : 0
        fresh = t > 0 && Date.now() - t < staleMs
        if (fresh && t !== stamp) {
            stamp = t
            const next = front === 0 ? frameB : frameA
            next.source = fileUrl(framePath) + "?" + t
        }
    }

    Rectangle { anchors.fill: parent; color: "#131416" }   // under the wallpaper, in case it can't load

    Image {
        id: wallpaper
        anchors.fill: parent
        source: root.fallback ? root.fileUrl(root.fallback) : ""
        fillMode: Image.PreserveAspectCrop
        sourceSize.width: width
        sourceSize.height: height
        asynchronous: true
    }

    Item {
        id: overlay
        anchors.fill: parent
        enabled: false
        opacity: root.showing ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 800 } }

        Rectangle {  // dims the wallpaper so the picture reads from across the room
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.rgba(0.027, 0.031, 0.039, 0.42) }
                GradientStop { position: 0.5; color: Qt.rgba(0.027, 0.031, 0.039, 0.46) }
                GradientStop { position: 1.0; color: Qt.rgba(0.027, 0.031, 0.039, 0.80) }
            }
        }

        // the picture is 1920×1080; on another shape of screen it is fitted and centred
        readonly property real fitW: Math.min(width, height * 16 / 9)

        Image {
            id: frameA
            anchors.centerIn: parent
            width: overlay.fitW
            height: overlay.fitW * 9 / 16
            sourceSize.width: width
            sourceSize.height: height
            cache: false
            asynchronous: true
            visible: root.front === 0
            onStatusChanged: if (status === Image.Ready && root.front !== 0) root.front = 0
        }
        Image {
            id: frameB
            anchors.centerIn: parent
            width: overlay.fitW
            height: overlay.fitW * 9 / 16
            sourceSize.width: width
            sourceSize.height: height
            cache: false
            asynchronous: true
            visible: root.front === 1
            onStatusChanged: if (status === Image.Ready && root.front !== 1) root.front = 1
        }
    }

    FolderListModel {
        id: folder
        folder: root.frameDir ? root.fileUrl(root.frameDir) : ""
        nameFilters: [root.frameName || "lock.svg"]
        showDirs: false
        showHidden: false
        onStatusChanged: root.check()
        onCountChanged: root.check()
    }

    Timer {
        interval: 15000
        running: true
        repeat: true
        onTriggered: {
            root.check()  // a picture that stopped changing goes stale here
            if (root.frameDir) {  // and a fresh look at the folder, for a picture that changed
                folder.folder = ""
                folder.folder = root.fileUrl(root.frameDir)
            }
        }
    }
}
