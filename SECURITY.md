# Security

Report security problems privately through GitHub's security-advisory feature when available.

Scout does not require credentials and does not disable TLS verification. Public release builds use the operating system trust store through `truststore`.

Project files can contain sensitive research material. Users should review reports and archives before sharing them publicly.

The desktop interface shows archived pages and error details only as plain text; it has no web engine and never runs archived scripts. It opens web links only for `https://web.archive.org` captures, and only opens files that resolve inside the project folder. Secrets in request URLs are redacted from diagnostics.
