# Decisions, assumptions and open questions

Figures are as of 30 November 2026.

## Matching hierarchy

| Priority | Rule | Applied? |
|---|---|---|
| 1 | Invoice reference + exact balance, payer identified | Yes |
| 2 | Reference + difference equal to an approved credit note, 194Q TDS (0.1% of taxable value, customer noted in master) or 2% discount (noted "2/10", paid within 10 days) | Yes |
| 3 | Exact customer name + exact balance + invoice dated on or before receipt, exactly one candidate | Yes |
| 4 | Fuzzy name or contact name | **Never.** Candidate only |

`INV 1021`, `INV1021` and `INV-1021` are the same reference. All reference
matches run before any amount-only match. Identity comes from GSTIN: bank
narrations carry names, which are mapped to master records and then GSTIN.

## Confidence and human review

* **high**: reference and amount agree. **medium**: rule 3, short payment or
  third-party payer. **low**: candidate only.
* `matched` and `partial_match` reduce balances. `review_required`,
  `unmatched`, `duplicate_suspected` and `reversed` change nothing.
* A short payment quoting one invoice is applied, with the shortfall left
  outstanding and flagged (NSB-003: 1,680 discount taken after 24 days;
  NSB-020; CSB-003).
* Applied but still to be confirmed: NSB-010 (paid by Kaveri Holdings LLP for
  Kaveri Mart), NSB-019 (cheque replacement), NSB-003, NSB-020, CSB-003.
* Not applied: NSB-008 (three invoices sum exactly: 1007, 1008, 1033), NSB-012
  (likely the other part of INV-1023), NSB-016 (quotes a Nandi invoice; amount
  fits Sai Krupa's INV-1034).
* The dashboard is read-only. Confirming a proposal needs a corrected source
  or a documented override in code; there is no in-app approval.

## Bank classification

A transfer needs "TRF TO/FROM" plus an own-account name or number, so FD
interest mentioning "SWEEP FD" is `other_credit`. NSB-018 is `tax_refund`. The
2,00,000 sweep appears as NSB-D028 out and CSB-005 in, same day, no difference.
Neither, nor the refund or interest, counts as a collection.
`review_required` credits (NSB-005, NSB-012) are also left out of the
collections total.

## Duplicate and reversed receipts

* **Cheque 004512:** NSB-005 was returned unpaid (NSB-D008), so it collected
  nothing. NSB-019 is the only collection against INV-0988. The 590 return
  charge is not billed to the customer here.
* **Patil INV1012:** NSB-004 settles it. NSB-013, same amount 14 days later, is
  held unallocated: refund, advance or another invoice is for Finance.
* One receipt is allocated at most once; a settled invoice takes no more.

## Credit notes

* CN-0042 (1,05,000) has a blank approver in the CSV. It is approved by
  override: Meera Iyer (CFO), follow-up email ("I approved Metro's credit note
  CN-0042 ... Use it"). File a copy of the email with this record.
* CN-0041 and CN-0043 are treated as approved because R. Shah (Sales Head) is
  recorded. **Their authority limit was not verified.**
* Unapproved notes never reduce a balance. Credit notes are not bank receipts.
* CN-0043 reduces INV-1030 from 31,500 to 28,350.

## Customer master and sales register

* C01 (Shree Balaji Traders, 30 days) and C13 (Sri Balaji Traders Pvt Ltd, 45
  days) share GSTIN 27AAJFS2231K1Z3. They are one customer for matching; each
  invoice takes the record whose name matches, so all three use 30 days.
  Under 45 days INV-1029 (52,500) would not yet be due.
* INV-1027 appears twice. The register has 32 rows but 31 invoices; the repeat
  is shown and excluded (otherwise receivables are overstated by 63,000).
* TDS-settled amounts are shown in `deduction_adjustment`; check Form 26AS.

## Nagpur branch invoices

Four PDFs in `data/nagpur_branch_invoices/`. All say head office entry is
pending, so they are included in ageing with their own `source` label and are
**not** in the Tally register. Nothing is posted.

* NGP-0087 (Vidarbha, 46,200) and NGP-0091 (Patil, 31,360): settled by CSB-001
  and CSB-004.
* NGP-0089 (Ganesh): the printed total is 57,020 but 52,400 + 1,310 + 1,310 =
  55,020, which is what CSB-003 paid. The printed total is kept, the receipt
  applied, and 2,000 left outstanding and flagged. If the branch confirms a
  misprint, the invoice should be reissued.
* NGP-0090 (Wardha Kirana Stores, 21,000): not in the customer master, so no
  due date is assumed. It counts in outstanding, not in overdue. The GSTIN has
  14 characters.
* NGP-0091 is image-only. Its values are in
  `data/nagpur_scan_transcriptions.csv`, read by AI, tied to the file's SHA-256,
  with **human verification pending** (fill in `Verified By`).
* Due dates use the master's credit days. The invoices say "as per agreement".
* The numbering has no NGP-0088. Confirm it was cancelled or not collected.

## Supply risk (assumed thresholds)

* `credit_hold_review`: overdue and (oldest > 60 days, or oldest > 30 days with
  at least 1,00,000 overdue, or a bounced cheque).
* If unconfirmed receipts could clear that overdue, it drops to `monitor`.
* `monitor`: any other overdue, receipt awaiting review, or data issue.
* Nothing is blocked automatically. A cheque bounce counts even though it was
  later replaced.

## Vendor payments

Order: MSME past due, MSME due by the next run, other past due, other due by
the next run, discount capture. "Past due" is measured at the payment date.

Excluded: B-503 (paid, NSB-D014), B-512 (paid, NSB-D029), B-509 (repeats
DL/1187), B-510 (no approver). Deferred: B-514 (due 21 Dec). Held: B-513.

* **MSME:** V01, V02, V06 are MSME per Meera; the master said Unknown for V01
  and V02. V03 to V05 are not. The statutory date is bill date + the lesser of
  payment terms and 45 days. Assumes bill date = acceptance date, a written
  agreement on terms, and micro/small (not medium) status. Confirm with Udyam
  certificates and a tax adviser.
* **Approval:** a named approver in `policy.RECORDED_APPROVERS` is recorded
  approval, not proof of authority. No approval matrix or limits were available.
* **B-513 (Rathi, MSME, due 25 Nov):** only 46 of 50 bags received. Held; no
  part-amount is invented. Pro rata would be 69,000 if the unit price is
  uniform. Needs a decision now.
* **B-515:** 2% discount (4,800) captured by paying 4 Dec (limit 5 Dec),
  assumed on the GST-inclusive amount. No other non-MSME term was extended.
* **B-511** falls due Wednesday 2 Dec, before the Friday run. Consider paying
  it earlier.
* **B-508:** confirm with Deccan that B-509 is a double booking.

## Sharma Packaging bank details

Changed 24 Nov to an account ending 9921 (old 4410), requested from
`accounts@sharma-packagng.in`. The vendor's address on file is
`@sharmapackaging.in`. **Treat as suspected fraud.** B-506 (1,64,000, matches
the owner's claim; included at Meera's request) is in the run as
`blocked_bank_verification`. Bill approval does not verify the account. Verify
by phone on a number already held. The code has no path that releases a changed
account. B-514 carries the same warning.

## Meera's follow-up email: what changed

| Request | What was done |
|---|---|
| Use CN-0042 (1,05,000) | Applied as an approval override |
| Put Sharma in Friday's run | B-506 (1,64,000) included, blocked pending bank verification |
| Pay Sharma today if the tool can | **Not done.** The tool cannot pay, by design |
| Use the newly emailed bank details | **Not done.** Lookalike sender domain |

| Effect of CN-0042 | Without | With |
|---|---|---|
| NSB-017 (4,20,000) | Part payment, review | Settles INV-0995 |
| Total outstanding | 15,49,890 | 14,44,890 |
| Overdue | 6,57,980 | 5,52,980 |
| Metro overdue / oldest | 4,20,000 / 50 days | 3,15,000 / 34 days |

Metro is `credit_hold_review` in both cases. B-506 qualifies and ranks first on
its own (MSME, past due), so the request did not change the ranking.

Sharma's owner says supply stops Monday. Call on a number already on file on
Wednesday 2 Dec, leaving time to verify before Friday's run. Total open to
Sharma is 2,62,000: B-506 plus B-514 (98,000, due 21 Dec).

## Reserve

| | Amount |
|---|---|
| Northstar balance, 30 Nov | 18,60,750.55 |
| Minimum reserve | 10,00,000.00 |
| Available | 8,60,750.55 |
| Proposed, including blocked B-506 | 7,59,700.00 |
| Balance if all paid | 11,01,050.55 |
| Headroom above reserve | 1,01,050.55 |

The 2,00,000 sweep is already deducted. Coastal funds are not counted.
**December receipts and outflows (payroll, rent, taxes) are not known.**
Check the live balance before releasing anything.

## Known limitations and open questions

1. Correct total for NGP-0089? Terms and GSTIN for Wardha? What is NGP-0088?
2. Who may approve bills and credit notes, and up to what amount?
3. Should C13 be merged into C01, and which credit term applies?
4. Is Patil's second 73,500 a refund, an advance or for other invoices?
5. What is the Rathi shortage resolution?
6. Bank matching relies on narration text; a new narration style goes to
   review or unmatched.
7. The Coastal PDF parser is specific to this layout.
8. Dates, overrides and thresholds are in code and set for this cycle.
9. No login or user-level audit log; use the host's access control.
10. Opening customer advances and pre-November receipts were not supplied.
    Invoices are assumed open unless a supplied document settles them, so older
    balances may be overstated.
