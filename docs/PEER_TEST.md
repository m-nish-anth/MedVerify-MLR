# 25-minute peer review session

**Prepared, awaiting a volunteer.** No human observations, feedback-driven fixes or time savings have been recorded. Browser tests check the controls only. One volunteer playing several roles can reveal usability problems. The exercise cannot demonstrate independent clinical review.

## Prepare the A20 workflow

1. Choose this workflow or the [paired alternative](#optional-paired-study) before recruiting. Use separate sessions and records. Invite a willing adult peer who has not seen the answer key.
2. Use a disposable local SQLite demo with fixture inference and networking disabled. In a default local checkout, run `uv run --frozen python -m app.cli demo` and open [the demo](http://127.0.0.1:8000) in one browser tab. Check that the sidebar shows **Demo role** and **Reset demo**. Choose **Reset demo → Start fresh**. As Author, confirm A20 opens at revision 3 on P07. Resets leave prior records in the database.
3. Open the [offline facilitator worksheet](peer-session.html) directly from disk in a separate window. Keep this guide private. Only read the prompts aloud. Do not record a name, contact, screen, voice, patient information or other identifying details. Use only the synthetic draft and built-in demo roles. The local app retains actions and reasons, so use a generic training sentence for the decision.
4. Spend minutes 0–3 reading the invitation and agreeing on a deletion date. Explain that participation is voluntary and withdrawal has no penalty. Start only after clear agreement. If declined, close the worksheet without recording anything. On withdrawal choose **Stop and discard**, or **Discard notes** after the session. Delete any saved copies and dispose of the isolated training workspace as agreed.

## Facilitator key

These are expected behaviors, never observations. Start each task by reading its worksheet prompt. Allow silence. Offer a neutral prompt only on request, then mark a correct result as assisted. If an earlier failure blocks a later task, pause the timer, restore the required starting state yourself and resume. Preserve the original outcome. If recovery is impossible, record the dependent task as blocked by setup.

| Minutes | Task | What to check on the first attempt |
|---|---|---|
| 3–7 | Locate the mismatch | The participant links NORVASC code 58151-354-77 to the bottle of 90 in section 16. The draft says 300. A hold is warranted even though the other number appears nearby. |
| 7–12 | Correct one paragraph | As Author, use **Preview correction**. Identify P07, the 300 → 90 change and 19 unchanged bodies. **Apply and recheck** creates revision 4. Linked paragraphs have separate checks. Evidence matched still needs review. |
| 12–15 | Review the evidence | From that corrected P07 check, change **Demo role** to Reviewer. **Claim review → Record decision → Evidence checked**. Enter a synthetic reason such as “Verified code and count in the training label.” Save. The reviewer cannot publish or edit. |
| 15–18 | Undo the correction | Return to Author on the same check. **Undo** opens a preview. **Apply and recheck** restores 300 in a new revision 5. The mismatch returns. Prior decisions belong to their earlier revision. |
| 18–21 | Trace and export | Switch to Auditor. Open **Audit trail** for A20. Find both applied changes and the restored body in the event details. Check **Verified** before choosing **Export JSON**. Confirm a download. If verification fails, stop the export. |
| 21–24 | Interpret Performance | Open **Performance** and select the 20-case challenge. The first pass has 5/8 required citations despite 8/8 routed. The same cases reached 8/8 citations on retest. **Your workspace** contains live role-scoped counts. The benchmark is recorded. |
| 24–25 | Debrief | Ask for the hardest step and one change. Record the closest priority category. Offer to discard the record. Confirm permission again before downloading. |

Record each task as correct independently, correct with help, incorrect, timed out, blocked by setup or skipped. A declined task is skipped and unobserved. Note the highest observed difficulty, from a brief hesitation to a wrong conclusion. Count timeouts and incorrect attempts separately from setup failures and skips. Active seconds include prompt reading and scoring, exclude pauses and are rounded down per task. They measure time in each exercise, not application latency.

The worksheet keeps observations in memory. Reloading loses them. **Download JSON** saves only the protocol, six anonymous task records, priority category and elapsed seconds. The app’s audit download is separate and contains simulated events. Do not attach that file to participant notes. Keep observations outside Git, use a local private folder and delete by the agreed date.

## After a real session

Select one observed obstacle. Record the expected action, observed outcome, help given and a short de-identified description in a local issue draft. Reproduce it with synthetic data, add a failing browser test, make one focused change and rerun the test. Record the before and after Git revisions. With fresh consent, retest on a comparable task. Report both attempts, any help and remaining failures. A repeat participant has prior practice. Leave any unperformed step marked pending.

## Optional paired study

Use this separate 25-minute protocol only for a manual versus assisted comparison. Apply the consent and privacy steps above. Use the [blank paired sheet](peer-observations.csv) instead of the workflow worksheet. Use a random study code without a name mapping. Keep rows local and never pool the two protocols.

| Minutes | Task | Record without prompting |
|---|---|---|
| 0–3 | Practice on A20. Explain what evidence checked means. | Whether the participant separates evidence from release |
| 3–9 | Verify one task manually by finding the product code and complete row in the selected label. | Seconds to first correct decision, source visits, errors |
| 9–15 | Use New document for the other task. Compare the passage, open the quotation and explain the mismatch. | The same measures and any missing qualification |
| 15–20 | Preview a correction in two tabs. Confirm in one tab, then attempt the obsolete preview. | Whether a 412 can be recovered without losing the original |
| 20–25 | State the remaining risk and the change that would help most. | One concrete friction point, severity and the participant's wording |

Alternate order and task allocation across participants. Do not coach after the timer starts. The administrator should verify the selected pinned snapshot before starting. A changed public link is grounds to use the archived version or postpone the task.

* Task A uses LIPITOR v8. Enter “NDC 58151-156-77 is supplied in a bottle of 60.”
* Task B uses ZOCOR v11. Enter “NDC 78206-181-02 is supplied in a bottle of 30.”

Keep the answer key separate from the participant. Both are intended holds with a count of 90 in the specified pinned rows. These are public development exercises, excluded from the scored set.

Use one line per attempt, including wrong decisions and failures. For the stale-preview exercise, open both tabs **before** previewing, using the same Author session and identical current run. After applying one preview, the second should be rejected. Reopen the current draft and verify the first correction survives. Follow the same feedback and retest process as above.
