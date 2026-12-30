import test from 'node:test';
import assert from 'node:assert/strict';
import { buildExamSummary } from './schemeSummary.ts';
import type { GradingScaleDTO, ResultSchemeDetailDTO } from '../api/results.ts';

test('Std 5 Semester and Unit summary text shows overall and own grade tables clearly', () => {
  const std1To8Scale: GradingScaleDTO = {
    id: 1,
    name: 'Std 1-8 A1-D',
    basis: 'PERCENT',
    bands: [],
  };
  const evs1Scale: GradingScaleDTO = {
    id: 2,
    name: 'EVS-I marks',
    basis: 'MARKS',
    bands: [],
  };
  const evs2Scale: GradingScaleDTO = {
    id: 3,
    name: 'EVS-II marks',
    basis: 'MARKS',
    bands: [],
  };
  const scales = [std1To8Scale, evs1Scale, evs2Scale];
  const examNameById = new Map<number, string>([
    [1, 'Semester 1'],
    [2, 'Unit Test 1'],
  ]);
  const subjectNameById = new Map<number, string>([
    [10, 'Marathi'],
    [11, 'EVS I'],
    [12, 'EVS II'],
  ]);

  const scheme: ResultSchemeDetailDTO = {
    id: 100,
    class_name: '5',
    academic_year: '2026-27',
    version: 1,
    status: 'DRAFT',
    pass_percent: 35,
    rank_basis: 'PERCENT',
    overall_scale_id: 1,
    overall_scale: std1To8Scale,
    exams: [
      {
        id: 101,
        exam_type_id: 1,
        kind: 'DIRECT',
        display_order: 1,
        show_pass_fail: true,
        grade_scale_id: null,
        sources: [],
        components: [
          { subject_id: 10, code: 'TOTAL', display_label: 'Total', max_marks: 100, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
          { subject_id: 11, code: 'TOTAL', display_label: 'Total', max_marks: 60, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
          { subject_id: 12, code: 'TOTAL', display_label: 'Total', max_marks: 40, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
        ],
      },
      {
        id: 102,
        exam_type_id: 2,
        kind: 'DIRECT',
        display_order: 2,
        show_pass_fail: false,
        grade_scale_id: null,
        sources: [],
        components: [
          { subject_id: 10, code: 'TOTAL', display_label: 'Total', max_marks: 20, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
          { subject_id: 11, code: 'TOTAL', display_label: 'Total', max_marks: 20, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
          { subject_id: 12, code: 'TOTAL', display_label: 'Total', max_marks: 20, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
        ],
      },
    ],
    subjects: [
      { subject_id: 10, kind: 'SCORED', counts_in_total: true, counts_in_pass: true, display_order: 1, grade_scale_id: null },
      { subject_id: 11, kind: 'SCORED', counts_in_total: true, counts_in_pass: true, display_order: 2, grade_scale_id: 2 },
      { subject_id: 12, kind: 'SCORED', counts_in_total: true, counts_in_pass: true, display_order: 3, grade_scale_id: 3 },
    ],
    groups: [],
  };

  const semSummary = buildExamSummary(scheme, scheme.exams[0], scales, examNameById, subjectNameById);
  assert.equal(semSummary.overallGradeLine, 'Overall grade table: Std 1-8 A1-D');
  assert.equal(
    semSummary.ownGradeTablesLine,
    'Own grade tables (used in all exams that show subject grades): EVS I = EVS-I marks, EVS II = EVS-II marks, other subjects = Std 1-8 A1-D',
  );
  assert.equal(
    semSummary.subjectGradesLine,
    'Subject grades shown for: Marathi, EVS I, EVS II',
  );

  const unitSummary = buildExamSummary(scheme, scheme.exams[1], scales, examNameById, subjectNameById);
  assert.equal(unitSummary.overallGradeLine, 'Overall grade table: Std 1-8 A1-D');
  assert.equal(unitSummary.ownGradeTablesLine, null);
  assert.equal(unitSummary.subjectGradesLine, 'Subject grades: not shown, only the overall grade');
});

test('Std 9 Semester and Unit summary text shows exam unit scale and grade-only own tables', () => {
  const std9SemScale: GradingScaleDTO = {
    id: 10,
    name: 'Std 9-10 (A-E)',
    basis: 'PERCENT',
    bands: [],
  };
  const std9UnitScale: GradingScaleDTO = {
    id: 11,
    name: 'Std 9-10 Unit (A-E)',
    basis: 'PERCENT',
    bands: [],
  };
  const wsScale: GradingScaleDTO = {
    id: 12,
    name: 'Std 9-10 W.S. (Marks)',
    basis: 'MARKS',
    bands: [],
  };
  const peScale: GradingScaleDTO = {
    id: 13,
    name: 'Std 9-10 R.S.P./P.E. (Marks)',
    basis: 'MARKS',
    bands: [],
  };
  const scales = [std9SemScale, std9UnitScale, wsScale, peScale];
  const examNameById = new Map<number, string>([
    [1, 'Semester 1'],
    [2, 'Unit Test 1'],
  ]);
  const subjectNameById = new Map<number, string>([
    [20, 'Marathi'],
    [21, 'W.S.'],
    [22, 'P.E.'],
  ]);

  const scheme: ResultSchemeDetailDTO = {
    id: 200,
    class_name: '9',
    academic_year: '2026-27',
    version: 1,
    status: 'DRAFT',
    pass_percent: 35,
    rank_basis: 'PERCENT',
    overall_scale_id: 10,
    overall_scale: std9SemScale,
    exams: [
      {
        id: 201,
        exam_type_id: 1,
        kind: 'DIRECT',
        display_order: 1,
        show_pass_fail: true,
        grade_scale_id: null,
        sources: [],
        components: [
          { subject_id: 20, code: 'WRITTEN', display_label: 'Written', max_marks: 100, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
          { subject_id: 21, code: 'TOTAL', display_label: 'Total', max_marks: 50, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
          { subject_id: 22, code: 'TOTAL', display_label: 'Total', max_marks: 100, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
        ],
      },
      {
        id: 202,
        exam_type_id: 2,
        kind: 'DIRECT',
        display_order: 2,
        show_pass_fail: false,
        grade_scale_id: 11,
        sources: [],
        components: [
          { subject_id: 20, code: 'TOTAL', display_label: 'Total', max_marks: 20, include_in_total: true, include_in_pass: true, is_required: true, display_order: 1 },
        ],
      },
    ],
    subjects: [
      { subject_id: 20, kind: 'SCORED', counts_in_total: true, counts_in_pass: true, display_order: 1, grade_scale_id: null },
      { subject_id: 21, kind: 'GRADE_ONLY', counts_in_total: false, counts_in_pass: false, display_order: 2, grade_scale_id: 12 },
      { subject_id: 22, kind: 'GRADE_ONLY', counts_in_total: false, counts_in_pass: false, display_order: 3, grade_scale_id: 13 },
    ],
    groups: [],
  };

  const semSummary = buildExamSummary(scheme, scheme.exams[0], scales, examNameById, subjectNameById);
  assert.equal(semSummary.overallGradeLine, 'Overall grade table: Std 9-10 (A-E)');
  assert.equal(
    semSummary.ownGradeTablesLine,
    'Own grade tables (used in all exams that show subject grades): W.S. = Std 9-10 W.S. (Marks), P.E. = Std 9-10 R.S.P./P.E. (Marks), other subjects = Std 9-10 (A-E)',
  );
  assert.equal(
    semSummary.subjectGradesLine,
    'Subject grades shown for: Marathi, W.S., P.E.',
  );

  const unitSummary = buildExamSummary(scheme, scheme.exams[1], scales, examNameById, subjectNameById);
  assert.equal(unitSummary.overallGradeLine, 'Overall grade table: Std 9-10 Unit (A-E)');
  assert.equal(unitSummary.ownGradeTablesLine, null);
  assert.equal(unitSummary.subjectGradesLine, 'Subject grades: not shown, only the overall grade');
});
