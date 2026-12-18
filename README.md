# Comic Reader

A Cover-inspired comic and manga reader for Windows, written in Python + Qt (PySide6).

## Run

Double-click **run.bat**. The first run creates a local .venv and installs the dependencies;
after that it starts straight away. You can also pass a file: run.bat "D:\Comics\Saga 01.cbz".

Optional: **build_exe.bat** builds a standalone dist\ComicReader\ComicReader.exe with PyInstaller.

## Features

* Formats: CBZ/ZIP, CBR/RAR (RAR4 + RAR5 via Windows' built-in tar.exe), CB7/7Z, CBT/TAR, PDF,
  EPUB (images only), folders of images (JPEG, PNG, GIF, BMP, WEBP). The real format is detected
  from the file contents, so a mislabelled .cbz that is really a RAR still opens.
* Library: add folders, cover thumbnails, shelves (one per sub-folder), All / Continue reading /
  Favorites / Unread / Read views, search, sorting, read/unread status, page count, current page,
  favourites, "Show in File Explorer", automatic rescan when files are added or removed,
  folder.jpg used as a folder-comic cover, open standalone files, drag & drop.
* Reader: single page, double page (cover alone, wide spreads kept alone), continuous vertical
  scroll (webtoons), manga right-to-left mode (per book), fit page/width/height/original, zoom,
  crop page borders, night mode, page background colour, page thumbnail strip, go to page,
  named bookmarks, reading progress saved per book, fullscreen, natural page sorting.
* Mouse: click the left/right third of a page to turn, drag to pan, wheel at the page edge turns
  pages, Ctrl+wheel zooms, double-click toggles fullscreen.

Press **F1** in the app for the full keyboard shortcut list.

## Data

Library, progress, bookmarks and settings: %APPDATA%\ComicReader\library.json.
Thumbnails and extracted RAR/7Z pages: %LOCALAPPDATA%\ComicReader\cache (safe to delete).

## Code layout

| File | What it does |
| --- | --- |
| comic_reader/archive.py | Format support behind one ComicSource interface, natural sort |
| comic_reader/library.py | Folder scanning, shelves, cover thumbnails |
| comic_reader/library_view.py | Library screen |
| comic_reader/reader.py | Reader screen (layouts, fits, zoom, manga, thumbnails, bookmarks) |
| comic_reader/main_window.py | Window, menus, fullscreen, drag & drop |
| comic_reader/store.py | JSON persistence |
| comic_reader/samples.py | Generates sample comics: python -m comic_reader.samples |
| tests/smoke_test.py | Headless end-to-end test (test.bat) |

## Google Drive

There are two ways to read comics stored in Google Drive.

### 1. Google Drive inside the app (Drive API)

Choose **Google Drive** under CLOUD in the left sidebar (or menu **Google Drive > Browse Google Drive**).
Sign in, browse **My Drive** and **Shared with me**, and double-click a comic. It is downloaded in the
background (with a progress bar and Cancel) into `%LOCALAPPDATA%\ComicReader\gdrive_cache\<file id>\` and
opened in the reader. Reading progress and bookmarks are stored by Drive file id, so they survive
clearing the cache or renaming the file.

* Right-click a comic for **Keep offline** (never removed automatically), **Remove download from cache**,
  and read/unread.
* **Cache...** shows the cache size, sets the cache size limit (default 2048 MB; the oldest downloads
  that are not kept offline are removed first) and clears the cache.
* The app asks only for read-only access to your Drive. The sign-in token is stored in
  `%APPDATA%\ComicReader\gdrive_token.json`; **Sign out** deletes it.
* If you are offline, comics already downloaded can still be opened; listings need a connection.
  If the saved sign-in expires or is revoked, the app asks you to sign in again.

#### One-time setup: create client_secret.json

Google requires every desktop app to have its own OAuth client. Create one once:

1. Open https://console.cloud.google.com/ and sign in with your Google account.
2. Create a project (project picker in the top bar > **New project**), e.g. "Comic Reader".
3. **APIs & Services > Library** > search **Google Drive API** > **Enable**.
4. **Google Auth Platform** (OAuth consent screen): user type **External**; fill in app name and email;
   under **Audience > Test users** add your own Google account.
5. **Clients** (APIs & Services > Credentials) > **Create client** > application type **Desktop app** > **Create**.
6. **Download JSON**. In Comic Reader, open Google Drive, click **Set up Google Drive access**, then
   **Choose file...** and pick the downloaded file. It is copied to `%APPDATA%\ComicReader\client_secret.json`.
   (You can also put it, named `client_secret.json`, in the comic-reader folder.)
7. Click **Sign in**. Your browser opens Google's sign-in; if Google shows "Google hasn't verified this app",
   click **Continue** (it is your own app), allow read-only Drive access, then return to Comic Reader.

### 2. Google Drive for desktop

If Google Drive for desktop is running, **Add Google Drive folder** finds the synced **My Drive** folder
(checks the configured mount point and every drive letter, e.g. `G:\My Drive`) and adds it to the library
like any local folder. If Drive for desktop is installed but not running, start it first.

## Appearance

* **Apple-style UI**: an iPadOS-inspired layout with a grouped sidebar (LIBRARY, SHELVES, CLOUD),
  a pill-shaped search bar, segmented controls, rounded cover cards with a smooth hover lift,
  and gentle view transitions.
* **Themes**: the theme button in the top right (or **View > Appearance**) cycles
  **Liquid Glass > Dark > Light**, and the choice is remembered.
* **Liquid Glass**: translucent frosted-glass panels for the sidebar, top bar, search pill,
  buttons and the reader's floating bars.
* **Background cover slideshow**: in Liquid Glass, your stored covers (local library covers and
  cached Google Drive covers) drift slowly behind the library and Google Drive views at low opacity,
  with a smooth crossfade. It pauses while you read. Turn it on or off with
  **View > Background Slideshow**.
* **Continue Reading**: a strip at the top of All Comics to jump back into books you started.
* **Reader**: full-bleed pages with a floating glass top bar and bottom page scrubber that fade out
  while you read and come back when you move the mouse or click the centre of the page.

## Google Drive covers

Drive does not create thumbnails for comic archives, so the app fetches just the cover without
downloading the whole file: CBZ/EPUB covers are read from the ZIP directory at the end of the file,
CBR/CBT covers come from the first few megabytes of the archive, and PDFs use Drive's own thumbnail.
Loaded covers are cached in `%LOCALAPPDATA%\ComicReader\gdrive_thumbs` so they appear instantly next time.
Files that cannot produce a cover show a file-type badge.

## Tests

Double-click **test.bat** (or run it from a terminal) to run all test suites. Sample comics used by
the tests are generated in `samples/` on first run (`python -m comic_reader.samples`).
