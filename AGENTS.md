# PersistPal development instructions

PersistPal is a community fansite that builds tools, guides, and reference material for the MMORPG Persist Online. See [README.md](README.md) for the project overview.

## Start the local preview

To preview the site, run this single command in Command Prompt. Leave that window open while previewing the site at [http://127.0.0.1:4000/](http://127.0.0.1:4000/).

```cmd
cd /d "%USERPROFILE%\Documents\GitHub\PersistPal" && jekyll serve
```

If the preview is already running, reuse it. Do not start a hidden or background server. If `jekyll serve` fails, report the error and stop; do not retry through a different launcher.

## Public repository privacy

- Keep secrets and personal information out of commits, issues, pull requests, and published output. This includes credentials, API keys, tokens, private URLs, the maintainer's real name, usernames, email addresses, and absolute paths that expose a Windows user profile.
- Use placeholders and environment-relative paths in examples. Keep real credentials, local configuration, and raw game logs outside the repository. Check screenshots and generated files for personal information before including them.
- Review the staged diff and Git author name and email before committing. Use only a public author identity approved for this project.

## Working on the site

- The site uses Jekyll, Sass, and plain JavaScript and is hosted on GitHub Pages.
- Edit the root pages, shared Jekyll templates in `_layouts/` and `_includes/`, Sass in `css/` and `_sass/`, or JavaScript in `scripts/`, as appropriate. `_site/` contains generated output, including files already tracked by Git. Make changes in the source files and review any regenerated output included in the change.
- Preview affected pages after changes to templates, styles, or browser behavior. Check the relevant interaction and shared navigation when they are affected.
- Keep tool, wiki, and reference content left-aligned to the shared page gutter, as on Modifiers. Keep that alignment when setting a maximum width, and check the sidebar-to-content spacing on a wide desktop viewport.
- Tool pages should show the tool directly, without a generic visible page heading or introductory description. Set `hide_heading: true` and `hide_description: true` in their front matter; keep useful page metadata, and only add visible introductory text when Pawel asks for it.
- Map preview links must always display the exact label `Map Preview` across the website. Use `_includes/map-preview-link.html`, which enforces this shared label.
- Keep one current world map export in `images/world-map/`. Map updates overwrite that set; do not retain patch-versioned map image folders.
- When writing about item rarities, use the [verified item rarity palette](_maintenance/rarity-colors.md) for color values and tier names.

## Local Persist Online installation on Windows

The verified install path is `%USERPROFILE%\AppData\Local\Persist Online`. It contains `Launcher.exe` and the `PersistOnlineClient_Data` directory. To check the installation in PowerShell, including from a sandbox that redirects `LOCALAPPDATA`, use:

```powershell
$persistOnlineRoot = Join-Path $env:USERPROFILE 'AppData\Local\Persist Online'
Test-Path -LiteralPath (Join-Path $persistOnlineRoot 'Launcher.exe') -PathType Leaf
Test-Path -LiteralPath (Join-Path $persistOnlineRoot 'PersistOnlineClient_Data') -PathType Container
```

If the game was installed elsewhere, check the **Persist Online** Start menu shortcut's target. Keep the resolved path local. Inspect game files in place and keep local client files and raw dumps out of the repository.

## Reviewing game patches

Follow the [patch review checklist](_maintenance/README.md) when asked to update PersistPal for a new patch. It links the repeatable client checks to the site files they update. Add a check to that workflow when a new tool starts using versioned client data.
