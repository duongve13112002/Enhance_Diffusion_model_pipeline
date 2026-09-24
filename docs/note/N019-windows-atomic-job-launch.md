# N019: Atomic Windows Job Ownership Before Model Launch

Status: primary Windows API research and local source/no-model diagnostic; implementation and independent failure qualification pending. Owner: project PM and DevOps/QA. Created: 2026-09-23. No note superseded.

## Question and purpose

Can a project-owned Windows model process or venv launcher start a descendant before the parent assigns the launcher to its kill-on-close Job? The answer controls SAM, editor and FLUX service lifecycle guarantees, teardown evidence and whether another request can safely acquire the GPU after an error.

## Sources and evidence

- [Microsoft `AssignProcessToJobObject`](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-assignprocesstojobobject), accessed 2026-09-23, documentation: after a process is associated with a Job, its later children inherit Job membership by default. This does not establish ownership of descendants created before association.
- [Microsoft `UpdateProcThreadAttribute`](https://learn.microsoft.com/en-us/windows/desktop/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute), accessed 2026-09-23, documentation: `PROC_THREAD_ATTRIBUTE_JOB_LIST` supplies Job handles at process creation on Windows 10 and later. It requires a correctly populated `STARTUPINFOEX` path; the current Python `Popen` call does not use it.
- [Microsoft process creation flags](https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags) and [thread suspension](https://learn.microsoft.com/en-us/windows/win32/procthread/suspending-thread-execution), accessed 2026-09-23, documentation: `CREATE_SUSPENDED` prevents the new primary thread from running until `ResumeThread`; a custom launcher would need the primary thread handle.
- Local source inspection on 2026-09-23: `sam3_process_ownership.py` defines `WindowsJob.assign`; `sam3_process.py`, `editor_process.py`, `editor_smoke.py`, `flux2_smoke.py`, `flux2_reference_smoke.py` and `flux2_private_http.py` start `subprocess.Popen` with the project venv Python before calling `assign`. Their assignment-failure cleanup does not prove that an already-started interpreter descendant exited.
- Bounded no-model Windows diagnostic on 2026-09-23: a venv launcher spawned the real interpreter before a simulated Job-assignment failure. Both processes exited in that one trial, so it demonstrates the pre-assignment execution window, **not** an observed orphan. A separate Python `STARTUPINFO.lpAttributeList={"job_list": ...}` probe left the process outside the Job; that shortcut is not accepted as atomic association.

## Findings and limits

The current six launch paths have an ownership race. A successful assignment and a passing cleanup report from one run do not exclude a pre-assignment descendant in another timing. The fresh FLUX HTTP v4 run recorded two real n=0 callers and observed complete teardown, but it remains historical evidence rather than lifecycle certification after independent QA identified this race. No reference-bearing HTTP or full correction capability is inferred from it.

The documented candidate remedies are (a) native `CreateProcessW` with `STARTUPINFOEX` and `PROC_THREAD_ATTRIBUTE_JOB_LIST`, assigning the Job at process creation, or (b) create suspended, assign, then resume with a retained thread handle. Both require a carefully owned Windows process wrapper, explicit executable path/argument quoting, bounded handle inheritance and failure cleanup. Their feasibility in this repository is under design review; neither is implemented or experimentally qualified yet. Linux process-group/parent-death semantics must remain separate.

## Decision impact and validation still required

Use a reusable project process-ownership helper, not six independent workarounds. Before model/GPU requalification, prove with a real no-model venv proxy and a deliberately failed association that no descendant executes unowned or survives; test successful launcher/interpreter Job membership, handle closure, timeout/cancellation/shutdown and a foreign/unowned PID. CPU tests must run on Windows and Ubuntu (with Windows-specific live cases explicitly skipped on Linux). Then rerun stale base/service/HTTP reports, and separately run n>0 service and quality trials. Changing a hash-bound call site invalidates its prior report rather than retroactively upgrading it.

The [decision log](../../implementation-notes.md) and [R1 status](../../tasks/STATUS.md) record the pause and risk. No secret, model download, paid service or GPU work was used to produce this note.
