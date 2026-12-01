# 06 · Build and deploy

This section covers how to build a site for publishing, put it on hosting or your own server, pack it into a Docker image and run several sites on different engine versions. It is for whoever deploys the site - a person or an AI agent in the builder role.

> **Installed the engine without Docker?** Then in every command replace everything up to and including the image name (`ghcr.io/fmstm/heron:…`) with the word `heron`. More - [in the installation section](00-install.md#without-docker).

As in [02 · First site](02-first-site.md), commands are run from the folder that holds the site folder `my-site`.

## Two kinds of result: a folder or an image

You can get the built site in two forms:

| | The `dist/` folder | An nginx image |
|---|---|---|
| How to build | `heron build` | `scripts/site.sh <site> image` |
| What is inside | HTML, images, sitemaps, `.heron-nginx.conf` | nginx-unprivileged, static files, a config for this site |
| Where to deploy | any static hosting, your own nginx | any server with Docker, k8s |
| 301, 410, own 404 | include `.heron-nginx.conf` in your nginx | already included |

The kind is chosen by the build command, not when the site is created: the same site folder builds both ways. More - [`23` §5](../spec/23-distribution.md#two-outputs).

## Draft and production builds

A draft (dev) and a production (prod) build differ by a **flag of the build command**, not by a different engine image:

| | `--env dev` (the default) | `--env prod` |
|---|---|---|
| search engines | the site is closed: `noindex` and `Disallow: /` | the site is open |
| counters from `analytics` | not added | added |
| build label (version, time, commit) | the theme may show it | not shown |

The `--strict` flag turns warnings into errors - it is mandatory for a production build. Each property can be overridden separately with the environment variables `SITE_INDEXABLE` and `SITE_ANALYTICS`. Pass them into the container with the `-e` flag: a variable set only in your terminal does not reach the engine. This gives a preview that looks like a production build but is closed to search engines:

```bash
docker run --rm -e SITE_INDEXABLE=false -v "$PWD:/site" -w /site --user "$(id -u):$(id -g)" ghcr.io/fmstm/heron:prod build my-site --env prod
```

**A separate domain for the draft build.** A draft build deployed to its own address must link to that address, not to the production domain. For this, in `site.yaml`:

```yaml
site:
  domain: example.com          # production
  domains:
    dev: dev.example.com       # canonical, sitemap, hreflang, robots point here in the draft build
```

The environment name in `domains` is the same as in the `--env` flag: one switch controls both indexing and the domain.

## One site

The production build of one site:

```bash
docker run --rm -v "$PWD:/site" -w /site --user "$(id -u):$(id -g)" ghcr.io/fmstm/heron:prod build my-site --env prod --strict
```

The finished site appears in `my-site/dist/`. What to know about this folder:

- **A rebuild into the same folder** removes what is no longer on the site (deleted and unpublished pages, old addresses) and does not touch foreign files.
- **A failed build** or a strict build with warnings changes nothing in `dist/` - the previous successful version stays there.
- **`static/` cannot quietly replace a generated file** - that is error `E026`. If you need your own `robots.txt`, allow the replacement explicitly: `build.overrides: [robots.txt]`.

Exit codes of `heron build`:

- 0 - built;
- 1 - error, `dist/` untouched;
- 2 - wrong flags or arguments;
- 3 - the site is written, but the final plugin action (`on_build_finished`) failed.

Then the folder can be uploaded to any static hosting. In that case 301 redirects and 410 responses are set up with the hosting tools from the files `dist/redirects.map` and `dist/gone.map` (the second appears only if `gone` is set in `site.yaml`). Or serve the folder with your own nginx - see below.

### Your own nginx on a server

`dist/.heron-nginx.conf` holds a ready `server {}` block together with the 301 and 410 rules. It is included **in the `http` context** of nginx, like the config of any site. An example for Debian/Ubuntu with nginx installed via apt:

```bash
sudo mkdir -p /var/www/my-site && sudo cp -r my-site/dist/. /var/www/my-site/
sudo cp my-site/dist/.heron-nginx.conf /etc/nginx/sites-enabled/my-site.conf
# in the file, fix root to /var/www/my-site and listen/server_name for your host
sudo nginx -t && sudo systemctl reload nginx
```

The first two lines copy the site and its config, the third is a reminder to fix the paths and host name in the copied config, the last one checks the config and reloads nginx.

**301 and 410 are case-sensitive.** Every old address is a separate rule `location = "/old/" { return 301 "/new/"; }`, a prefix from `gone` is a `location ^~` rule. So `/About/` and `/about/` stay different addresses, as everywhere in the engine.

The consequence: 301 and 410 fire only on an exact case match. A request for `/about/` with the entry `/About/` gets 404 - for Latin and Cyrillic alike. If you need that variant of the address too, add it to `redirect_from` (or `gone`) as a separate line.

There is no need to set `map_hash_bucket_size` or the `nginx.hash_sizes` key in `site.yaml` any more: the key is obsolete and does nothing.

**Hidden files** (`/.git/…`, `/ru/.env`, `/media/.x`) answer 404 in the root, under every language, in `media/` and `assets/`. Only the `/.well-known/` folder is available.

The config turns on security headers, HSTS for a year including subdomains (the `Strict-Transport-Security` header) and the service address `/healthz` for checking that the server is alive. If the domain does not work over https yet or has subdomains without https, set `nginx.hsts` in `site.yaml` and rebuild the site - ["Security headers, methods and the log"](#security-headers). The config writes the log to `/var/log/nginx/access.log` in its own format; on a server without this folder, fix the path in the `access_log` line. Details - in [`22`](../spec/22-deploy.md).

If nginx is installed on the machine where the build runs, the engine runs `nginx -t` on the built config itself and writes the result to the report. If it fails, it is a warning, and with `--strict` an error.

### Look at it locally

```bash
docker run --rm -it -p 127.0.0.1:8000:8000 -v "$PWD:/site" -w /site --user "$(id -u):$(id -g)" ghcr.io/fmstm/heron:prod serve my-site
```

This is the same preview as in step 2 of the first site. In the container it listens on all interfaces by itself, so there is no need to write the `--host 0.0.0.0` flag. The preview shows the same 404 page a visitor will see, builds the site into a temporary folder and keeps the site folder clean.

What the preview does not imitate: 301, 410 and the closing of hidden files. The `smoke` run - an automatic check of the finished image (more below) - checks them, and `site.sh serve` starts a real nginx where all of this works.

## An image from the site repository

Usually a site lives in its own repository on GitHub, with no engine clone next to it. The site's Docker image is built by a ready reusable HERON workflow - you do not need to write your own Dockerfile. Add a file to the site repository:

```yaml
# .github/workflows/image.yml in the site repository
name: image
on:
  push:
    branches: [main]

jobs:
  image:
    uses: FMSTM/HERON/.github/workflows/site-image.yml@prod
    permissions:
      contents: read
      packages: write
    with:
      env: dev          # dev or prod
      engine: prod      # engine tag: prod, beta or X.Y.Z
```

On every push to `main` the workflow builds the site with the engine from the image, packs `dist/` into nginx using the recipe of the same HERON version, starts the image, runs the smoke check and pushes the image to `ghcr.io/<owner>/<repository>:<environment>`.

What you can set in `with:`:

| Input | Default | What it does |
|---|---|---|
| `env` | `dev` | build environment |
| `engine` | `prod` | engine tag: `prod`, `beta`, `dev`, `X.Y.Z`, `@sha256:<digest>` allowed |
| `path` | `.` | site folder inside the repository, no `..` |
| `image` | `ghcr.io/<owner>/<repository>` | site image name |
| `tag` | environment name | image tag |
| `strict` | `auto` | `auto` - strict for `prod`; `true`/`false` |
| `nginx_image` | the official nginx image pinned by digest | `nginx -t` runs on it before the image build |
| `export_docs` | `false` | raw documentation files into `static/` |
| `push` | `true` | `false` - build and check without pushing |

If `engine` names an exact version, the image recipe and the smoke check are taken from the tag `vX.Y.Z`. The tag `v0.1.0` was released before `scripts/smoke-site.sh` existed, so the workflow does not work with it: use `prod` or `beta` or a newer version.

The workflow returns the `image` output - the full name of the built image with its tag.

The `export_docs` input is needed only by the site of the engine itself. Before the build, the same engine image puts the raw documentation files of this version into the site's `static/` - `agents/{ru,en}/**`, `schema/<major.minor>/*.json` and `AGENTS.md`; only the `static/` folder is mounted for writing. An ordinary site does not need to turn it on ([`22` §4](../spec/22-deploy.md)).

Until beta is released to prod, for beta call the workflow as `@beta` together with `engine: beta`.

### The outer nginx in front of the site image <a id="outer-nginx"></a>

The site image is nginx with everything the site needs: security headers, CSP, browser cache, 301 and 410 from `site.yaml`, the 404 page, closed hidden files. It listens on port 8080 without TLS. In front of it the server has an outer nginx, and its job is three things: accept TLS, send mirrors (www, old domains) to the main domain and http to https. A ready minimal block - replace `example.com` with your domains, and the port with the one the site container is published on (`docker run -p 127.0.0.1:8080:8080 …`):

```nginx
# the main domain: TLS and passing to the site container
server {
    listen 443 ssl;
    server_name example.com;
    ssl_certificate     /etc/letsencrypt/live/example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/example.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}

# mirrors: www and old domains - 301 to the main one with the same path
server {
    listen 443 ssl;
    server_name www.example.com old-example.com;
    ssl_certificate     /etc/letsencrypt/live/example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/example.com/privkey.pem;
    return 301 https://example.com$request_uri;
}

# http: 301 to https of the main domain with the same path
server {
    listen 80;
    server_name example.com www.example.com old-example.com;
    return 301 https://example.com$request_uri;
}
```

The certificate of the mirrors must cover their names too (one certificate for all domains or one of their own each). If the certificate is issued over http (certbot with `--webroot`), add `location /.well-known/acme-challenge/` with the `root` of the certbot folder to the port 80 block, and move `return` into `location /`.

**The outer nginx adds no headers of its own and does not cache.** No `add_header Cache-Control`, `expires`, `Content-Security-Policy`, `Strict-Transport-Security`, `Permissions-Policy`, `X-Frame-Options`, `Cross-Origin-Opener-Policy`, `X-Content-Type-Options`, `Referrer-Policy` or `proxy_cache` in these blocks, and no `gzip` for them either: the site image gives the headers and the compression, and a second set from the outer nginx would double them or override them, while a cache on the proxy would serve an old page after a deployment. The `proxy_set_header` lines of the sample are needed: by `X-Forwarded-For` the image learns the visitor address for its log. The inner config, in turn, knows nothing about domains: mirrors and https live only here.

### The HERON script on the site <a id="heron-script"></a>

One HERON script per site - HERON analytics and the chat, as set in the HERON dashboard. The site knows only the site number from the dashboard (the "Sites" section): it goes into `site.yaml` or into the configurator (the "HERON services" group, the "HERON site number" field):

```yaml
services:
  heron: hs_01JDX8Q7M2K9V4T6R3N5P8W1ZC       # the short form: only the site number
```

The default hub is the production one (`https://hub.heron.software`). For the dev hub and first tries - a block:

```yaml
services:
  heron:
    site: hs_01JDX8Q7M2K9V4T6R3N5P8W1ZC
    env:
      dev: {hub: https://dev-hub.heron.software}   # the dev build goes to the dev hub
      prod: {}                                     # the working one - to production
```

The engine inserts one `l.js` tag with the site number into the `<head>` of every page of an enabled build and opens the hub in the browser security policy; the theme does nothing for it. What to load - analytics, the chat - is decided by the dashboard: the chat is turned on there with a button, without rebuilding the site.

- **The chat and the HERON script.** If both `services.heron` and the older `services.chat` are on, a shared build connects only the HERON script and skips the chat tag with a warning: otherwise the widget would come twice. When moving to `services.heron`, turn the chat on in the HERON dashboard and remove `services.chat` (or clear the chat key in the studio). Environments that do not overlap (`chat` on dev, `heron` on prod) - each works in its own.
- **Allowed addresses.** The hub answers only the addresses from the HERON dashboard - both the script and the chat. Add the domain of every build where the service is on to the site's allowed addresses, working and dev alike. The build reminds you itself: the report of every such build has a note with its domain ("HERON: site dev.site.example (the dev build) - this domain must be in the allowed addresses…"); `--strict` does not count it.
- **The number is not a secret**, it is visible in the page code. An empty number - the script is not connected, the build is green, the report has a "no number" note; clearing the number in the studio turns the script off, the block with the hub and the environments stays.
- **Consent and privacy.** Before the visitor's consent the script sends only anonymous page views and keeps nothing in the browser; after "Accept" it keeps the choice and a visitor id. With `services.heron` the white theme always shows the "Accept / Decline" banner - also in the dev build without counters: this is intended, the site asks for analytics consent in any case. A custom theme passes the choice itself - [04 · Theme and design](04-theme.md#heron-consent). Mention HERON analytics and the chat in the privacy policy.

Details - `20` §5, "`services.heron`".

### The HERON Chat chat on the site <a id="heron-chat"></a>

The chat is connected with one block in `site.yaml` or in the configurator (the "HERON services" group), the theme does nothing for it:

```yaml
services:
  chat:
    widget: hcw_DTTQXXFWX2X8F6XHB1RQXBRN8G   # the key from the HERON Chat dashboard
    host: https://dev-hub.heron.software      # for the dev hub; without the line - the production host
    env: [dev]                                # first only on the dev build
```

The engine itself inserts the chat script into the pages of that build and opens the browser security policy for it. Check two places outside the site: in the HERON Chat dashboard add the domain of every build where the chat is on to the chat's allowed addresses (the working domain with `www.` is there by default, the dev domain is not, and without it the widget does not open; the build report names its domain, as for the HERON script), and mention the chat in the privacy policy: it keeps a visitor id in the browser and loads without cookie consent, as a functional part of the site. The key appears in the dashboard after the domain is bound: until then the block can live without `widget` - the chat is simply not connected, the build is green. Clearing the key in the studio turns the chat off. When everything works on dev, add `prod` to `env`. For new sites the [HERON script](#heron-script) is handier: the chat is turned on in it in the dashboard. Details - `20` §5, "The `services` block".

### Security headers, methods and the log <a id="security-headers"></a>

Every response of the site image - a page, 301, 404, 410, 405, a theme file, an image, `/healthz` - carries the same set of headers, each exactly once:

| Header | Default value | What it does | Where it changes |
|---|---|---|---|
| `Content-Security-Policy` | scripts, styles, fonts and images only from the site (plus the enabled counters) | a foreign script on a page does not run | does not change; counters - `analytics` |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` | the browser goes to the site only over https | `nginx.hsts` |
| `Permissions-Policy` | camera, microphone, location, payment, autoplay and the rest are off, full screen - only for own pages | a page cannot ask the browser for too much | `nginx.permissions` |
| `X-Frame-Options` | `SAMEORIGIN` | another site cannot show yours in a frame | does not change |
| `Cross-Origin-Opener-Policy` | `same-origin` | a window opened from another site cannot reach yours | does not change |
| `X-Content-Type-Options` | `nosniff` | the browser does not guess the file type | does not change |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | other sites get only the domain, without the page address | does not change |

The keys are in [`20` §5](../spec/20-data-contract.md), the configurator writes them too (the Site tab, the boxes "https only", "Browser features" and "Server log"):

```yaml
nginx:
  hsts:
    max_age: 1y        # 0 - the header is not sent
    subdomains: true   # subdomains too
    preload: false     # the browser preload list
  permissions:
    geolocation: self  # a "how to get here from me" map
    autoplay: self     # a video in the background of the first screen
  log_ip: masked       # masked | full | off
```

**HSTS.** If the domain does not work over https yet or has subdomains without https, set `subdomains: false` or `max_age: 0`. A browser that already got the header remembers it until the old time runs out - turning it off does not act at once.

**Preload (`preload`) is a decision that is hard to undo.** The mark allows putting the domain into the list built into Chrome, Firefox and Safari: the site opens only over https even on the very first visit. The list itself is extended by a request at hstspreload.org, the mark in `site.yaml` does not file it. Removal from the list takes months - until new browser versions come out, and all that time the domain **and all its subdomains** must work over https. That is why the engine requires `max_age` of at least `1y` and `subdomains: true` (the hstspreload.org rules), otherwise the build stops with `E011`.

**Browser features.** The value is `none` (off), `self` (only the pages of the site), `*` (any sites, those embedded in a frame too) or `https://…` addresses together with `self`. The feature name comes from the list browsers know; a typo is `E011` with a hint. A video of the site with the `autoplay` attribute (the background of the first screen) does not start by itself without `autoplay: self`, and its picture in picture button appears only with `picture-in-picture: self`.

**Videos from other sites** (YouTube, Vimeo) are not embedded in a frame by the engine: the CSP allows frames only from its own address, and this is not configurable. The engine has no separate embedding module. `Cross-Origin-Opener-Policy` does not concern frames - only windows: if the site opens a payment or sign-in window through another site and waits for an answer from it through `window.opener`, this link breaks.

**Read only.** The site is static, so the server accepts only `GET` and `HEAD`. `POST`, `PUT`, `DELETE`, `OPTIONS`, `PATCH`, `TRACE` get `405` with the header `Allow: GET, HEAD`. Forms are sent not to the site but to a separate service (`heron-relay`).

**Compression.** Next to every page, style, script, sitemap and svg the build puts a ready compressed `.gz` copy, and nginx serves it without work for the processor; images, video and woff2 fonts are already compressed. The build folder grows by 2-17 % from this - the copies are small.

**The server log and personal data.** The inner nginx writes the request log to the output of the container (`docker logs`). It takes the visitor address from the `X-Forwarded-For` header that the outer nginx sets (the block above) and trusts it only when the request came from the same machine or a private network. Visitor IP addresses in the server log are personal data. By default (`log_ip: masked`) the last octet of an IPv4 address is zeroed (`203.0.113.0`), an IPv6 address is cut to its first three groups (`/48`): the log shows the network and the city, but not the person. `log_ip: off` - the address is not written at all; `log_ip: full` - it is written in full: then mention it in the privacy policy (what is written, why and for how long it is kept). The outer nginx itself keeps its own log with full addresses - it is set up on the server separately.

### Browser cache and file versions <a id="browser-cache"></a>

**After a theme update the cache does not get in the way.** Every link of a page to a theme file or a picture carries a version - a short fingerprint of the file content (a hash). For theme files it is in the name: `/assets/site.0123456789.css`. For pictures and other files from `media/` it is at the end of the address: `/media/photo.jpg?v=0123456789`. A new version of a file is a new address, and the very first page load takes the new file, however long the old one sits in the browser cache. That is why addresses with a version are served for a year with `immutable`, addresses without one (`/assets/site.css`, `/media/photo.jpg` - old pages in a cache and other sites link to them) for a day, and pages with `no-cache`: an edit of the text shows at once.

Why pictures carry the version in the address and not in the name. Pictures are heavy: a second copy of each under a new name would double the build folder and the site image. An address with `?v=…` opens on any hosting - the server simply does not read this addition and serves the same file. One caveat: some CDNs and proxies cache without everything after `?`. There a picture replaced under the same name updates not at once. If that matters, put a new picture under a new name - that is what people do most of the time anyway.

The times are changed in `site.yaml` or in the configurator (the Site tab, the Browser cache box):

```yaml
nginx:
  cache:
    versioned: 1y   # addresses with a version (a hash in the name or ?v=), plus immutable
    assets: 1d      # theme files without a hash
    media: 1d       # media/ without ?v=
```

A time is a number of seconds or a number with a unit: `30m`, `12h`, `1d`, `7d`, `1y`. Pages get no time: the new file names arrive with them, and caching a page would delay the whole update. The keys - [`20` §5](../spec/20-data-contract.md), the serving rules - [`22` §5](../spec/22-deploy.md).

If your site appended `?v=…` to the addresses of styles and scripts itself (for example, with a Dockerfile step after `heron build`), remove that step: the engine versions the files itself - it gives theme files a hashed name and appends `?v=` to `media/` files (a `v` written by hand it replaces with the hash). Inside `.js` addresses are not rewritten - how to pass them to a script is in [04 · "How to include theme files"](04-theme.md#asset).

## Several sites: `scripts/site.sh`

If you run several sites, it is more convenient to work from a clone of the engine repository: it has the `scripts/site.sh` script, which does everything with one command.

```bash
git clone https://github.com/FMSTM/HERON.git && cd HERON
mkdir -p ~/sites
HERON_NOTES=en ./scripts/site.sh mysite new ~/sites/my-site
```

The first line downloads the engine and goes into its folder, the second creates the folder for sites if it does not exist yet. The third creates a site named `mysite` in the folder `~/sites/my-site`:

- in a terminal `new` asks the same questions as `heron new`, and creates the settings files `env/.env.mysite.dev` and `env/.env.mysite.prod`;
- the site folder may already exist and be under git;
- the site name in `site.sh` is Latin letters, digits and hyphens: the image name `heron-site-<site>` is built from it, and Docker does not accept Cyrillic. The site folder itself can be named anything;
- in the clone, `new` builds the engine image from the sources, and `ENGINE` does not affect this, so the first run takes a while.

From then on, each action is one command:

```bash
./scripts/site.sh mysite check dev     # report without building
./scripts/site.sh mysite build dev     # → out/mysite-dev
./scripts/site.sh mysite serve dev     # nginx image from out/ and preview on localhost:$PORT; build first
./scripts/site.sh mysite stop dev      # stop the preview
./scripts/site.sh mysite build prod
./scripts/site.sh mysite image prod    # image IMAGE_NAME:IMAGE_TAG
./scripts/site.sh mysite smoke prod    # start the image, check the codes
./scripts/site.sh mysite push prod     # to REGISTRY
./scripts/site.sh mysite init          # complete the folder after editing site.yaml
```

The site folder is mounted **read-only**: everything the build produces lives in `out/`, and the content stays clean. The previous result in `out/` is not wiped before a build: a failed build leaves the previous working site there, and a successful build removes outdated files by itself. The script works both in bash 3.2 (the macOS default) and without a terminal.

The settings of each site live in `env/.env.<site>.<environment>` and do not get into git. A sample with explanations - [`env/.env.example`](https://github.com/FMSTM/HERON/blob/prod/env/.env.example):

| Variable | What it sets |
|---|---|
| `SITE_PATH` | path to the site folder |
| `SITE_ENV` | `dev` or `prod` - what the site will be |
| `STRICT` | strict build |
| `ENGINE` | which engine builds it (below) |
| `IMAGE_NAME`, `IMAGE_TAG` | site image name |
| `REGISTRY`, `REGISTRY_CONFIG` | the registry for `push` and the docker config for it; empty - `push` is forbidden |
| `PORT` | preview port |
| `HERON_NOTES` | language of help, messages and comments in files: `ru` or `en` |

Form secrets (SMTP, webhooks) do not go here: the build is static, and everything it sees may end up in the HTML.

## Smoke run

The command `site.sh <site> smoke <environment>` starts the built image and checks that the site responds as it should. The check itself is done by `scripts/smoke-site.sh` - the site image workflow calls the same script. What is checked:

- the root and `robots.txt` answer 200, a nonexistent address - 404;
- every language from the build config answers 200 and serves its own 404;
- hidden and service files (`.heron-nginx.conf`, `.heron-manifest.json`) answer 404 in the root, under languages, in `media/` and `assets/`;
- **every** address from `redirects.map` answers 301 to where it was declared, and the target itself answers 200, without a second redirect;
- **every** exact address from `gone.map` answers 410.

If the check fails, the container is stopped and the nginx logs are printed. More - [`23` §5, "Checks and the smoke run"](../spec/23-distribution.md#checks-and-smoke).

## Engine versions

**The site itself pins which engine suits it** - with the first key of `site.yaml`, `heron:`:

```yaml
heron: ">=0.3,<0.4"
```

An engine outside this range refuses to build the site (error `E012`). Updating the engine for a site means changing this key: deliberately and one site at a time.

**Which engine `site.sh` builds with** is set by the `ENGINE` variable in the site's env file:

| Value | When |
|---|---|
| empty | the exact version from `site.yaml`, if it is exact there; otherwise the sources next to it; otherwise `:prod` |
| `ghcr.io/fmstm/heron:prod` | stable - the usual choice |
| `ghcr.io/fmstm/heron:0.1.0` | pin to a version |
| `source` | build from the sources next to it - only when you are editing the engine itself |

**Engine image tags:**

| Tag | What it is |
|---|---|
| `:X.Y.Z` | an exact version, never changes |
| `:prod` | what the sites run on |
| `:beta` | the next version being tried on live sites |
| `:dev` | engine development; not meant for sites |
| `:latest` | the latest release without a suffix (`vX.Y.Z`, but not `-rc`); an exact version is better for sites |
| `:sha-<commit>` | the build of a specific commit, for example `sha-55249f0` |

Which image you have is shown by `--version`: branch, commit and build time, for example `heron, version 0.1.0 (beta, 55249f0, 2026-10-08 19:12 UTC)`. The version number is the same for the whole development branch, and the commit tells you whether the beta is fresh. An engine built from the sources prints `(source, <commit>)`.

There is no moving `:X.Y` tag on purpose: a site must be able to pin itself to something that will not change under its feet tomorrow.

### Moving a site from 0.2 to 0.3 <a id="upgrade-0-3"></a>

The 0.3 engine is stricter about a production build: a page that still holds the stub text of `heron page` 0.2 (`TODO: what the visitor gets` in `description`, "Intro paragraph - what goes into the search snippet." in the text) does not build with `--env prod` - the error `E040` with the file and the field. Nor does a site with an SVG that holds executable content or a link to another file - the error `E043` with the list of files. The 0.2 engine published such sites, so check the site before you switch it to 0.3.

1. **Allow both engines for the site.** The first key of `site.yaml`: `heron: ">=0.2,<0.4"`. Then the site builds both with 0.2, which it runs on now, and with 0.3.
2. **Build the site with 0.3 in production mode on your machine.** The second command below (the `:beta` image is the 0.3 engine until it becomes `:prod`). The build goes into a temporary folder of the container and is published nowhere: only the list of errors matters.
3. **Finish the pages from the `E040` list.** Open each with `page add` and its key (the third command) and replace the stub text with your own - or remove a section you do not need.
4. **Fix the SVGs from the `E043` list.** The check is the fourth command (`check`): it names every SVG in `media/`, `static/` and in the theme that has a script, an `on*` handler, an instruction `<?…?>`, a DOCTYPE or something that pulls in another file (`url(…)` and `<use>` not to an `#id` of the same file, `@import`, a picture by address). The site serves such files as they are, and a file opened by a direct link would run in the browser - so 0.3 does not let them into prod. Open the file in the editor and save it again as a plain SVG (Inkscape: "Save As" → "Plain SVG"; Illustrator: "Export" → SVG, without "Preserve Illustrator Editing Capabilities"), remove scripts and links to other files - or replace the picture with a PNG. Gradients `url(#id)`, a picture inside the file (PNG, JPEG, GIF, WebP) and plain links in `<a>` may stay.
5. **Repeat step 2** until no errors are left, and only then switch the site to 0.3 (`ENGINE` in the env file of the site, or the `:prod` image after the release).

Folders without an `_index.md` of their own that 0.2 made (`services/` for `--folder services`) work in 0.3 as before. `check` suggests making such a folder a category - `heron category add services`. There is no hurry, but mind this: a section not translated into a language does not publish the pages inside in that language either. So `category add` asks the section fields in every language that already has pages in the folder and warns which translated pages drop out of prod if the translation is skipped; without a terminal (`-y`, `--answers` without an answer for that language) such a section is not written - `E039`, until you answer for the language or agree explicitly (`<language>: pending` in the answers). The same goes for a new page or a move that makes such a folder a section on the way. If the language files of one page disagree on shared fields (the type, the order, the cover, publishing), `check` says so with a warning: in 0.3 such fields are edited in the main language and written into every file.

```bash
docker pull ghcr.io/fmstm/heron:beta
docker run --rm -v "$PWD:/site" -w /site --user "$(id -u):$(id -g)" ghcr.io/fmstm/heron:beta build . --env prod --out /tmp/heron-03
docker run --rm -it -v "$PWD:/site" -w /site --user "$(id -u):$(id -g)" ghcr.io/fmstm/heron:beta page add services/roofing .
docker run --rm -v "$PWD:/site" -w /site --user "$(id -u):$(id -g)" ghcr.io/fmstm/heron:beta check .
```

A 0.2 theme is worth moving to the 0.3 contract too - a separate list in [07 · "Moving a theme from 0.2 to 0.3"](07-theme-author.md#migrate-0-3).

## Moving from a live site: addresses as they were <a id="keep-old-urls"></a>

A site that moves from Nuxt, Next or WordPress can keep its addresses entirely - without a 301 on every page. This way the search engine does not rebuild its index, and external links keep leading to the same place.

1. **Names as in the old addresses.** An address segment is a file name, a folder name or `slug`: lowercase Latin letters, digits, hyphens and underscores. The address `/ru/cases/landing_page` is the file `content/ru/cases/landing_page.md` (or any name with `slug: landing_page`). The engine takes the underscore without warnings; `page add` only hints that a hyphen is better for new addresses.
2. **The slash - as on the old site.** If the old addresses have no slash at the end (`/ru/cases/shop`, and the same in canonical, hreflang and sitemap), set in `site.yaml`:

   ```yaml
   urls:
     trailing_slash: never
   ```

   Then the canonical page address is without the slash, the language home is `/ru`, and `/ru/cases/shop/` answers with a 301 to `/ru/cases/shop` (the query string is kept). The configurator sets the same key: `heron setup`, the Site tab, the Page addresses box. Links in the text and in the theme are then written only from the root: a relative one (`plan.png`, `../x`) is error `E046` with the file and the line ([`20` §2](../spec/20-data-contract.md#trailing-slash)).
3. **Check against the list of old addresses.** Export the addresses of the old site (Search Console, the old `sitemap.xml`) into `old-urls.txt` and check:

   ```bash
   docker run --rm -v "$PWD:/site" -w /site --user "$(id -u):$(id -g)" ghcr.io/fmstm/heron:prod check my-site --old-urls old-urls.txt
   ```

   An address without the slash that matches a page is found; with and without the slash is one address. A warning stays only for an address that does not exist: give it `redirect_from` on the page that replaces it, or `gone`. The work is done when the summary says "without a path: 0". Details - [05 · "Moving from an old site"](05-seo.md#migrate-from-old-site).
4. **Check on the image.** `smoke` starts the built image: the root and the home of every language answer 200 (with `never` - `/ru`, and `/ru/` gets a 301 to it), all 301 and 410 are as declared. `heron serve` answers the same way: with `never` a page opens without the slash, an address with the slash goes to a 301.

## Checklist before deploying

1. `site.yaml` sets the domain, languages, `heron:` with a version range and the counters.
2. `build --env prod --strict` passes without errors.
3. The "Not filled in" summary in the report is empty or you accepted it deliberately.
4. `smoke prod` is green: 200, 404, all 301 and 410.
5. After deploying, the sitemap is submitted to Search Console.

## If an agent builds the site

The boundary is simple: **the agent builds, a person publishes.**

The agent runs `check`, `build --env prod --strict`, `serve` if needed, reads the report and fixes what belongs to its role. It hands in the result as the report `agents/work/report.md` and the list of questions `agents/work/questions.md`.

Publishing is not its job: you run `.heron/scripts/publish.sh`, `docker push`, `site.sh push`, `git push` and merge after reading the report and looking at the diff. Likewise not its business: `Dockerfile`, compose, `.env`, tokens and code in `plugins/`. The full list of boundaries is in [`roles/builder.md`](../roles/builder.md) and the kit's [`README.md`](../README.md).

---

Reference: [`22` · Deployment](../spec/22-deploy.md), [`23` · Distribution](../spec/23-distribution.md).
