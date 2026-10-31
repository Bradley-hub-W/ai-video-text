# Security policy

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | Yes (MVP baseline) |

## Reporting

Please report suspected vulnerabilities privately to the project maintainers. Do not
include real cookies, access tokens, private video URLs or personal media in a report.
Use synthetic URLs and redacted logs.

## Security model

AI Video Text is a local-first desktop application. It does not create a network
listener by default. The AI Skill is an in-process adapter over the same application
service.

- No bypassing login, CAPTCHA, paywalls, regional restrictions, DRM or other access
  controls. Restricted platforms return `PLATFORM_RESTRICTED`.
- Secrets are read only from environment variables and are never persisted. Logs
  redact URL query parameters, Authorization/Cookie headers, tokens and API keys.
- URLs are validated; localhost, private/reserved IPs and domains resolving to private
  addresses are rejected. Redirects are validated hop by hop for direct downloads.
- Media and model work use argv-based subprocesses with `shell=False`, timeouts,
  cancellation and size/duration/disk quotas.
- Automated export callers are restricted to configured roots. Desktop and CLI
  explicit user-selected output directories are treated as user authorization.
- Task deletion and 7-day retention remove task metadata and files. User-owned local
  video files are never deleted.

## Known boundaries

- The application relies on public page extractors and FFmpeg; platform policy changes
  are handled as errors, not by circumvention.
- Model files downloaded by faster-whisper come from Hugging Face. Verify model
  provenance and license for offline/enterprise deployments.
- Packaged distributions must complete dependency/FFmpeg license review before release.
