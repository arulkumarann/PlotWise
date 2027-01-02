# Our own web search

Two free programs that do the work Jina does, on our own computer and without a key:

- **SearXNG** finds pages (it asks DuckDuckGo and Yahoo in turn).
- **Crawl4AI** opens a page and gives its text.

PlotWise starts them when it needs them and stops them after 10 minutes without work, so they take no memory in between.

## Install (once)

On the server, from the PlotWise folder. It needs no admin rights, about 2 GB of disk and 5 to 15 minutes:

```bash
backend/.venv/bin/python search/install.py
```

On Windows: `python search\install.py`. It needs Python 3.11 or newer. Everything goes into `data/search`; delete that folder to remove it. Running it again updates it.

Then open **Data** on the website and press **Test it**.

## Which one is used

In **Settings, Sources**: *Main web search* and *Backup web search*. The backup takes over by itself when the main one fails, for example when
Jina's tokens are used up.

## What it will not do

It respects every site's `robots.txt`, and when a site refuses it, that site is left alone for 6 hours. It does not try to get past a block,
so 99acres and Housing.com give only what the search result itself says.
