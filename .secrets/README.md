# Opaque Runtime Secrets

This directory is the approved project-local location for runtime credential files. Only this README is tracked. Every other file below `.secrets/` is ignored by Git and excluded from the release manifest.

The user creates these files locally when their corresponding live integration is authorized:

```text
.secrets/huggingface.token
.secrets/gemini.api-key
.secrets/qwen-service.api-key
```

Each file contains only its credential as one UTF-8 text line, without quotes or a variable name. Restrict file permissions to the Windows user or service identity that runs the relevant service.

Do not paste credential values into chat, YAML, JSON, source code, environment templates, tests, commands or issue reports. Tell the agent only that the file exists and provide its project-relative path if it differs from the default.

Agents, shell commands and review tools must treat these files as opaque and must not open, display, search, copy, hash or stage their contents. The Python runtime loader is the only project component permitted to read them. It reads only the credential required by the selected operation, keeps it in memory for the shortest practical lifetime, passes it directly to the supported SDK argument and redacts it from logs, errors, traces and representations.

For Hugging Face, use a separate fine-grained or read-only token scoped to the required gated model. The authorized Python bootstrap process passes it directly through the selected Hugging Face/Transformers `token=` interface only while acquiring the snapshot. After the complete snapshot exists under `models/`, normal SAM inference uses local-only loading and does not read the token. Do not use an interactive/global login flow that persists it in a user-home cache or Git credential store.

For Gemini, pass the loaded value directly to `google.genai.Client(api_key=...)`. Do not hardcode it or export it into a global user/system environment.

For an external Qwen microservice, configure `qwen-service.api-key` only when the explicit HTTPS endpoint requires it. The OpenAI-compatible client loads the file lazily for SDK handoff. Managed-local loopback mode does not read this credential.

On Linux, restrict a credential file to its owning service identity, normally mode `0600`. On Windows, the loader validates a restricted owner/DACL allowlist rather than pretending POSIX mode bits are authoritative.

Missing or unreadable secrets block only the corresponding authorized live operation. Default CPU tests use dummy test-owned files under project-local temporary storage and never access these files.
