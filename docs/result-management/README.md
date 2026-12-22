# Result Management

One rulebook per standard and academic year holds all result rules. One backend engine
(backend/app/services/result_engine) calculates marks, grades, pass or fail and rank.
The frontend only displays results.

Wizard steps: 1 Exams, 2 Max marks, 3 Final result, 4 Grade table, 5 Check and activate.
Quick setup creates a DRAFT rulebook from the presets in backend/seed/rulebooks.
An ACTIVE rulebook is read-only: create a new version to change it.

Final result: Std 1 to 8 use Semester 2 only. Std 9 and 10 average Semester 1 and 2.
Unit tests show total, percent, grade and rank only (no pass or fail, no subject grades).
