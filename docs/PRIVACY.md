# Privacy and external services

Normal Archive Scout indexing and download operations communicate with the Internet Archive Wayback Machine and the archived URLs necessary to retrieve public captures.

Archive Scout 1.4.0 has no AI or other third-party content services. Archived bodies, keywords, reports and credentials are never sent anywhere other than the Wayback Machine requests needed to retrieve captures. The AI relevance feature of earlier versions was retired; an `ai` section left in an older `project.json` is kept unchanged but never read, and no API key is requested, stored or used.

The desktop interface stores only appearance and activity preferences, recent project folders and window geometry in `preferences.json` in the application-support folder. It opens web links only for `https://web.archive.org` captures (and, after a confirmation that names the address, a recorded redirect destination). Preserved pages are shown as plain text and never rendered, so viewing them does not contact any website.

Diagnostic exports intentionally omit raw project targets, keyword rules, executable paths, and raw error content where the existing diagnostic design can summarize them instead.
