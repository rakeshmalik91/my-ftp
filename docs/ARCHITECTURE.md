# Architecture Diagrams

System architecture diagrams for myFTP.

## High-Level Architecture

```mermaid
graph TB
    subgraph Client["Client (Browser)"]
        SPA[SPA Router\nstatic/spa.js]
        Header[Header & Breadcrumbs\nstatic/header.js]
        Player[Music Player\nstatic/music-player.js]
        Views[View Modules\nlisting, image, video, pdf, text, music]
        Modals[Modals\nshare, details, confirm]
    end

    subgraph Server["Server (Python)"]
        HTTP[ThreadingHTTPServer\nscripts/myftp/server.py]
        Handler[Request Handler\nscripts/myftp/handler.py]
        Views_py[View Renderers\nscripts/myftp/views.py]
        State[State & Config\nscripts/myftp/state.py]
        Listing[Listing Logic\nscripts/myftp/listing.py]
        Media[Media Metadata\nscripts/myftp/media.py]
        Images[Image Processing\nscripts/myftp/images.py]
        Transcode[Transcoding\nscripts/myftp/transcode.py]
        Subtitles[Subtitles\nscripts/myftp/subtitles.py]
        Exif[EXIF/TIFF\nscripts/myftp/exif.py]
    end

    subgraph External["External Tools"]
        FFmpeg[ffmpeg / ffprobe]
        Pillow[Pillow / pillow-heif]
        ExifTool[ExifTool]
        PDFjs["PDF.js (bundled)"]
    end

    Client -->|HTTP/WS| Server
    Server --> External
    SPA --> Header
    SPA --> Player
    SPA --> Views
    SPA --> Modals
    Handler --> Views_py
    Handler --> State
    Views_py --> Listing
    Views_py --> Media
    Views_py --> Images
    Views_py --> Transcode
    Views_py --> Subtitles
    Views_py --> Exif
    Media --> FFmpeg
    Images --> Pillow
    Images --> ExifTool
    Exif --> ExifTool
    Transcode --> FFmpeg
```

## SPA Navigation Flow

```mermaid
sequenceDiagram
    participant User
    participant Router as SPA Router (static/spa.js)
    participant Server as Server (serve.py)
    participant View as View Module

    User->>Router: Click link / Back / Forward
    Router->>Server: fetch(url, {headers: {'X-Requested-With': 'spa'}})
    Server-->>Router: Full HTML Document
    Router->>Router: DOMParser extracts #spa-view, chrome & scripts
    Router->>Router: Adopt modals into #spa-persist
    Router->>View: unmount previous view
    Router->>View: mount new view
    Router->>Browser: pushState/replaceState
    Browser-->>User: Updated URL, seamless transition
```

## Request Routing

```mermaid
flowchart TD
    Request[Incoming HTTP Request] --> Handler{Handler.do_GET/POST}
    Handler -->|/| Home[HomeHandler\nFolder list]
    Handler -->|/__static__/| Static[StaticHandler\nJS, CSS, PDF.js]
    Handler -->|/__uploads__/| Upload[UploadHandler\nPOST: upload, GET: serve]
    Handler -->|/<share>/| Folder[FolderHandler\nListing]
    Handler -->|/<share>/<path>| File[FileHandler\nFile serving]
    Handler -->|?raw=1| Raw[Raw file bytes]
    Handler -->|?zip=1| Zip[Folder as ZIP stream]
    Handler -->|?zipprogress=| ZipProg[ZIP progress JSON]
    Handler -->|?meta=1| Meta[JSON metadata]
    Handler -->|?infer=1| Infer[Folder type detection]
    Handler -->|?durations=1| Durations[Audio durations]
    Handler -->|?frame=1| Frame[Video first frame]
```

## Music Player Persistence

```mermaid
graph LR
    subgraph Persist["#spa-persist (Never Unmounted)"]
        Audio[<audio> Element]
        Controls[Player Controls]
        Queue[Playlist Queue]
        MediaSession[navigator.mediaSession]
    end

    subgraph Swappable["#spa-view (Swapped on Navigation)"]
        Listing[Folder Listing]
        ImageViewer[Image Viewer]
        VideoPlayer[Video Player]
        PdfViewer[PDF Viewer]
        TextEditor[Text Editor]
        MusicPopup[Music Popup]
    end

    Router --> Persist
    Router --> Swappable
    Navigation[Navigation] -->|Keeps| Persist
    Navigation -->|Swaps| Swappable
```

## Video Transcoding Pipeline

```mermaid
sequenceDiagram
    participant Client as Video Player (Browser)
    participant Handler as Server Handler
    participant Transcode as Transcode Module
    participant FFmpeg as ffmpeg (Background Thread)

    Client->>Handler: GET /video.mkv (Load Page)
    Handler->>Transcode: probe_codecs(video.mkv)
    Transcode-->>Handler: needs_transcode = true
    Client->>Handler: GET /video.mkv?transcode=1&status=1 (Poll)
    Handler->>Transcode: start_conversion()
    Transcode->>FFmpeg: ffmpeg -i ... -movflags +faststart <target>.part
    loop While converting
        Client->>Handler: GET ?transcode=1&status=1
        Handler-->>Client: {"status": "converting", "progress": 0.45}
    end
    FFmpeg-->>Transcode: Complete -> rename to <target>.mp4
    Client->>Handler: GET ?transcode=1&status=1
    Handler-->>Client: {"status": "ready"}
    Client->>Handler: GET /video.mkv?transcode=1 (Range: bytes=...)
    Handler-->>Client: 206 Partial Content (Seekable Playback)
```

## Image Processing Pipeline

```mermaid
flowchart TD
    Request[Thumbnail/Preview Request] --> Cache{Cache Hit in %TEMP%\myftp-images\?}
    Cache -->|Yes| Serve[Serve Cached JPEG]
    Cache -->|No| Semaphore[Acquire IMAGE_SEMAPHORE]
    Semaphore --> Lock[Acquire _image_lock(target)]
    Lock --> Detect{Format}
    Detect -->|Raw ARW/DNG/CR2...| Extract[Extract Embedded Preview via IFD/ExifTool]
    Detect -->|HEIC/TIFF/PSD| Decode[Decode via Pillow/ffmpeg]
    Detect -->|Video| Frame[ffmpeg seek 5% duration -> keyframe]
    Detect -->|Native JPEG/PNG/WebP| Resize[Fit to 320px Box via Pillow/ffmpeg]
    Extract --> Resize
    Decode --> Resize
    Frame --> Resize
    Resize --> Save[Save to %TEMP%\myftp-images\<hash>.jpg]
    Save --> Prune[Prune LRU Cache if > 4 GB]
    Prune --> Serve
```

## Folder Inference (Image/Music Detection)

```mermaid
sequenceDiagram
    participant Browser
    participant Server

    Browser->>Server: GET /folder/?infer=1
    Server->>Server: Walk subtree (recursive)
    Server->>Server: Count image/audio bytes & files
    Server-->>Browser: {is_image_folder: bool, is_music_folder: bool}
    Browser->>Browser: Cache in localStorage (1hr)
    Browser->>Browser: Show/hide Slideshow, Play All buttons
```

## Data Flow: File Listing

```mermaid
flowchart LR
    Request[GET /share/path/] --> Handler
    Handler --> State[Resolve Path\nscripts/myftp/state.py]
    State --> Listing[Generate Listing\nscripts/myftp/listing.py]
    Listing --> Kinds[Detect Types\nscripts/myftp/kinds.py]
    Listing --> Group[Group by Date\nToday, Yesterday, Last 7d...]
    Listing --> Sort[Sort: Name/Size/Date]
    Listing --> Filter[Search Filter ?q=]
    Listing --> Template[Render HTML\nscripts/myftp/views.py]
    Template --> Response[HTML / SPA Fragment]
```

## Tray App Architecture

```mermaid
graph TB
    subgraph Tray["tray.pyw (Qt/PySide6)"]
        TrayIcon[System Tray Icon]
        Menu[Context Menu]
        Prefs[Preferences Window]
        Config[Config Manager\ntray-config.json]
        ServerMgr[Server Process Manager]
    end

    subgraph Server["serve.py (subprocess)"]
        HTTPServer[ThreadingHTTPServer]
    end

    TrayIcon --> Menu
    Menu -->|Preferences| Prefs
    Menu -->|Start/Stop| ServerMgr
    Menu -->|Restart| ServerMgr
    Prefs --> Config
    Config -->|Save| ServerMgr
    ServerMgr -->|Spawn| HTTPServer
    ServerMgr -->|Monitor| HTTPServer
```

## Configuration Files

```mermaid
graph LR
    subgraph TrayConfig["~/.my-ftp/tray-config.json"]
        Shares["shares: [{name, path}]"]
        Host[host: 0.0.0.0]
        Port[port: 8999]
        Autostart[autostart: bool]
        OpenOnStart[openOnStart: bool]
        UploadsFolder[uploadsFolder: path]
    end

    subgraph ViewConfig["~/.my-ftp/view-config.json"]
        Sort[sort: name|size|date]
        Order[order: asc|desc]
    end

    CLI[Command Line Args] -->|Override| TrayConfig
    CLI -->|Override| ViewConfig
    TrayConfig --> Server
    ViewConfig --> Client[localStorage override]
```

## Log Flow

```mermaid
flowchart TD
    Server[serve.py] -->|INFO/WARN/ERROR| ServeLog[scripts/logs/serve-debug.log]
    Tray[tray.pyw] -->|ERROR| TrayLog[scripts/logs/tray-debug.log]
    ServeLog -->|Roll at midnight| Rotate[Keep 3 days]
    TrayLog -->|Roll at midnight| Rotate
    UI[Web UI Logs Popup] -->|Read| ServeLog
    TrayMenu[Tray Menu] -->|Open| ServeLog
```

## Deployment Diagram

```mermaid
graph TB
    subgraph Windows["Windows Machine"]
        Tray[tray.pyw\nSystem Tray App]
        Server[serve.py\nHTTP Server]
        Config[~/.my-ftp/\ntray-config.json\nview-config.json]
        Logs[scripts/logs/\n*.log]
        Temp[%TEMP%\myftp-images\nThumbnails cache]
        FFmpeg[ffmpeg.exe\nin PATH]
        ExifTool[lib/exif-tools/\nexiftool.exe]
    end

    subgraph Network["LAN"]
        Browser1[Phone/Tablet Browser]
        Browser2[Desktop Browser]
    end

    Browser1 -->|HTTP :8999| Server
    Browser2 -->|HTTP :8999| Server
    Tray -->|Manage| Server
    Tray -->|Read/Write| Config
    Server -->|Read| Config
    Server -->|Write| Logs
    Server -->|Read/Write| Temp
    Server -->|Spawn| FFmpeg
    Server -->|Spawn| ExifTool
```

## Module Dependency Graph

```mermaid
graph TD
    serve[serve.py] --> server[myftp/server.py]
    serve --> handler[myftp/handler.py]
    serve --> state[myftp/state.py]

    handler --> views[myftp/views.py]
    handler --> listing[myftp/listing.py]
    handler --> media[myftp/media.py]
    handler --> images[myftp/images.py]
    handler --> transcode[myftp/transcode.py]
    handler --> subtitles[myftp/subtitles.py]
    handler --> exif[myftp/exif.py]
    handler --> kinds[myftp/kinds.py]
    handler --> net[myftp/net.py]

    views --> listing
    views --> media
    views --> images
    views --> transcode
    views --> subtitles
    views --> exif
    views --> kinds

    listing --> kinds
    listing --> state

    media --> FFmpeg[ffprobe]
    images --> Pillow
    images --> ExifTool
    images --> FFmpeg
    transcode --> FFmpeg
    subtitles --> kinds
    exif --> Pillow
    exif --> ExifTool
    kinds --> net
```

## Network Topology

```mermaid
graph LR
    Internet((Internet))
    Router[Home Router\nNAT/Firewall]
    Windows[Windows Host\n0.0.0.0:8999]
    Phone[Phone\n192.168.x.x]
    Tablet[Tablet\n192.168.x.x]
    Laptop[Laptop\n192.168.x.x]

    Internet -.x Firewall .- Router
    Router -->|"Port Forward\n(optional)"| Windows
    Phone -->|LAN| Windows
    Tablet -->|LAN| Windows
    Laptop -->|LAN| Windows

    classDef local fill:#e1f5fe
    class Phone,Tablet,Laptop,Windows local
```