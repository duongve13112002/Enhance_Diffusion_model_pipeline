# Verbatim incident archived for the live character budget

- **2026-10-18 8 GB window wasted; PM claimed from stale memory** (user: "bạn hay tự quyết định sau đó nó lại fail"):
  - **Symptom:** 40 jobs, 46 Haiku calls; FLUX got the plain prompt and 0 references in 13/13 despite approved VN references in the store. The PM then denied they existed and overrode the 236 rule ("2B not OK -> Haiku").
  - **Root cause:** no one-job preflight; memory used instead of the store; outcome-deciding PM defaults were not shown to the user.
  - **Prevention:**
    - Before a multi-job or paid run, smoke one job and assert from its record that the references, the enhanced prompt and the verifier route reached the model.
    - Data facts come from the store or record.
    - Show outcome-deciding defaults to the user before the run.
    - Grep user rules first.
