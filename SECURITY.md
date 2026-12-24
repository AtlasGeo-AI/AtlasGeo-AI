> [Espanish](/docs/i18n/es/SECURITY.es.md) | **English**

# Security Policy

## Supported Versions

AtlasGeo AI is in early development. Only the `master` branch receives security fixes; once tagged releases are available, only the latest published release will be supported.

| Version | Supported |
|---|---|
| Latest (`master`) | Yes |
| Earlier versions | No |

## Reporting a Vulnerability

**Do not open a public issue** for a vulnerability.

Use GitHub's private vulnerability reporting feature: in the repository's **Security** tab, select **Report a vulnerability**. This makes the report visible only to the project maintainers.

If possible, include:

- The affected component (gateway, WebUI, an MCP, the sandbox, installer, and so on).
- Steps to reproduce the issue and the relevant version or commit.
- The impact you believe it may have.

## What to Expect

- We will acknowledge your report within about 7 days, though it may take longer if the team is busy.
- We will tell you whether we confirmed a vulnerability, why, and how we plan to address it.
- We will work with you on a fix and, if you wish, credit you when it is published.
- We follow coordinated disclosure. We ask you to wait until a fix is available before making details public, to protect people already using AtlasGeo AI. We will keep you updated and, if the fix takes longer than is reasonable, we can agree on a disclosure date together.
- We will not take action against you for good-faith security research and reporting.

## What Counts as a Vulnerability

Examples related to how AtlasGeo AI works include:

- Escaping the script sandbox (the AST validator and SQL guard).
- Reading or writing outside a workspace.
- Accessing the WebUI from outside `127.0.0.1`, or bypassing its token or `Host` check.
- Leaking credentials (for example, `.env` or PostGIS and Supabase connections).
- An MCP running system commands that it was not supposed to run.

## Known Risks

AtlasGeo AI lets an LLM run tools and code on your computer. Assume at least the following risks when using it:

| Risk | What can happen | How to reduce it |
|---|---|---|
| **LLM-generated code** | A script may do more than you asked. The sandbox (AST validation and SQL guard) reduces the risk, but does not provide complete isolation. | Review scripts before approving them, and run them as an unprivileged user. |
| **File access** | A script or MCP that leaves the workspace may read or overwrite data. | Always work inside a workspace and use copies of your original data. |
| **Destructive actions** | Layers or datasets may be deleted, `DROP` may be run in PostGIS, or QGIS or ArcGIS Pro may close with unsaved work. | Back up your data and save your project before starting a task. |
| **Credentials** | `.env`, PostGIS or Supabase connections, or your Earth Engine login may end up in logs, scripts, or notes. | Do not share your `~/.atlasgeo` folder, use accounts with minimal permissions, and do not upload `.env` to the repository. |
| **Prompt injection** | A document, imported note, or layer metadata may contain instructions that the LLM follows. | Import content only from trusted sources and review what the LLM proposes to do. |
| **Local WebUI** | Another program on the same computer may try to use the panel. It listens only on `127.0.0.1` and requires a token. | Do not expose the port to the network or share the token. |
| **Third-party software** | External MCPs, imported skills, and dependencies may have their own vulnerabilities. | Install only software you trust and keep dependencies up to date. |
| **Automated results** | A geospatial analysis may be wrong without warning (CRS, invalid geometries, incomplete data). | Review results before using them to make real-world decisions. |

AtlasGeo AI is provided without warranty (see [LICENSE](LICENSE)). Review what runs and back up your data.

## Out of Scope

- Issues in third-party software (QGIS, ArcGIS Pro, ENVI, PostGIS, and so on): report them to their maintainers unless AtlasGeo AI exposes or worsens the issue.
- Attacks that require physical access to the computer or that require the user to run malicious code themselves.
