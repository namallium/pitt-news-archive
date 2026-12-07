# Pitt News Archive | Migration workspace

A small, read-only local web project for the existing `pitt-news-backup/Pitt News Backup` directory. This is a Drupal-style migration preview, **not a Drupal installation**. It reads the retained `migration-tracker.csv`, story text, cleaned article HTML and actual image files directly on request. It does not copy or modify the backup.

## Start on your Mac

1. Unzip `news-migration-web.zip` inside `~/Desktop/pitt-news-backup`. The new folder should be next to `Pitt News Backup`, not inside it.
2. In Terminal:

```bash
cd ~/Desktop/pitt-news-backup
source .venv/bin/activate
cd news-migration-web
python server.py
```

3. Open **http://localhost:8765/** in Chrome. Leave Terminal running; Ctrl+C stops the server.

Python 3.9+ and BeautifulSoup4 are required. The virtual environment used for the news backup already has BeautifulSoup4. If setting up on another Mac with Python installed, create a venv and install `beautifulsoup4` with pip first. No web server framework, database, Node, or Drupal installation is required.

Alternative archive location or port:

```bash
python server.py --archive "/path/to/Pitt News Backup" --port 8766
```

## Project and archive layout

```text
pitt-news-backup/
  Pitt News Backup/          # existing, unchanged
    Giving News/
      migration-tracker.csv
      001 - .../
    Alumni News/
      migration-tracker.csv
      001 - .../
  news-migration-web/        # this project
    server.py
    static/
      style.css
      app.js
    README.md
```

## What you can do

- Browse Giving News and Alumni News, search by headline/summary/number, and filter internal/external stories.
- Preview saved articles with local images; missing image references are shown as placeholders, never silently downloaded.
- Copy the article title, summary/subtitle, original listing headline (when different), original source URL, external destination, and Drupal HTML.
- Download images directly from the backup. Banner downloads use `giving-005-banner.png` or an equivalent unique site/number filename; inline downloads use a unique site/number prefix unless already present. Thumbnail filenames stay as stored. These are download names only; existing archive filenames never change.
- The copyable HTML is generated in memory. Matching image URLs use the names displayed in the download panel and the default Drupal folder `/sites/default/files/assets/News/`. Override with `--drupal-path /sites/default/files/assets/news` if your upload folder is lowercase. Verify actual Drupal filenames, path, editor permissions and upload behavior on one article before bulk migration.
- Use “Story HTML (for a separate banner field)” if uploading a banner in its own Drupal field. If the archived body includes the banner, an additional full HTML option is available. Only the matched banner image is removed in the separate-field version; captions and other text are retained.
- Old Giving/Alumni hyperlinks are unwrapped by default in the copyable HTML, preserving their text. The toggle restores them for that view. External links remain. Old links in external-story destination fields are not rewritten. Embedded media references remain in the copyable HTML but are placeholders in the offline preview; external embeds depend on the provider and Drupal permissions.
- Mark stories migrated in the current browser. Progress is stored in browser localStorage, not in the archive, and is not shared across users or browser profiles.

## Sharing and safety

The server listens only on your own computer (127.0.0.1). A localhost link will not work on a teammate's computer. To share this project, give teammates the ZIP and access to the same backup in a University-approved shared location, then run with `--archive` pointing to their local/synced folder. For a single shared URL or team-wide migration status, ask your web/IT team to deploy an authenticated internal service; this development server is not a production hosting solution. Do not expose the backup or original logged-in HTML publicly. This app serves only the cleaned preview and selected story images, never the raw `original-page.html`, audit files or arbitrary folder contents. It makes no automated requests to the old website. Explicitly opening an external link in your browser is separate.

The workspace displays the retained trackers and files that actually exist at runtime. It does not certify backup completeness, recover missing thumbnails, verify external links or create Drupal nodes. The earlier audits still apply.
