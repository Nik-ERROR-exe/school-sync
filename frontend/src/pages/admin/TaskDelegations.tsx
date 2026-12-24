import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { toast } from 'react-hot-toast';
import { isAxiosError } from 'axios';
import {
  AlertTriangle,
  CalendarClock,
  Loader2,
  ShieldCheck,
  UserCheck,
  UserX,
  X,
} from 'lucide-react';
import api from '../../api';
import {
  delegationsApi,
  type ModuleDelegation,
  type ModuleKey,
} from '../../api/delegations';
import { getApiErrorMessage } from '../../utils/apiError';

interface TeacherItem {
  id: number;
  teacher_id: string | null;
  name: string;
  email: string;
  role: string;
  status: string;
}

const MODULE_ORDER: ModuleKey[] = [
  'TEACHERS',
  'STUDENTS',
  'CLASSES',
  'CLASS_TEACHERS',
  'SUBJECTS',
  'PROMOTION',
  'RULEBOOKS',
  'RESULTS_REVIEW',
  'TIMETABLE',
  'SUBSTITUTE',
];

const TaskDelegations: React.FC = () => {
  const { t } = useTranslation();
  const queryClient = useQueryClient();

  const [selectedTeachers, setSelectedTeachers] = useState<Record<string, number | ''>>({});
  const [confirmRevokeModule, setConfirmRevokeModule] = useState<ModuleKey | null>(null);

  const {
    data: delegations = [],
    isLoading: loadingDelegations,
    isError: delegationsError,
  } = useQuery<ModuleDelegation[]>({
    queryKey: ['admin', 'delegations'],
    queryFn: delegationsApi.list,
  });

  const { data: teachers = [], isLoading: loadingTeachers } = useQuery<TeacherItem[]>({
    queryKey: ['admin', 'teachers', 'active-for-delegation'],
    queryFn: async () => {
      const res = await api.get<TeacherItem[]>('/admin/teachers/');
      return res.data.filter((u) => u.role === 'TEACHER' && u.status === 'ACTIVE');
    },
  });

  const assignMutation = useMutation({
    mutationFn: ({ moduleKey, teacherId }: { moduleKey: ModuleKey; teacherId: number }) =>
      delegationsApi.assign(moduleKey, { teacher_id: teacherId }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['admin', 'delegations'] });
      toast.success(
        t('delegations.assign_success', {
          module: t(`delegations.modules.${updated.module_key}.label`),
          teacher: updated.holder?.name ?? '',
        })
      );
    },
    onError: (err) => {
      if (isAxiosError(err) && err.response?.status === 409) {
        toast.error(t('delegations.error_conflict'));
        queryClient.invalidateQueries({ queryKey: ['admin', 'delegations'] });
        return;
      }
      if (isAxiosError(err) && err.response?.status === 403) {
        toast.error(t('delegations.error_forbidden'));
        return;
      }
      toast.error(getApiErrorMessage(err, t('delegations.error_assign')));
    },
  });

  const revokeMutation = useMutation({
    mutationFn: (moduleKey: ModuleKey) => delegationsApi.revoke(moduleKey),
    onSuccess: (_res, moduleKey) => {
      setConfirmRevokeModule(null);
      setSelectedTeachers((prev) => ({ ...prev, [moduleKey]: '' }));
      queryClient.invalidateQueries({ queryKey: ['admin', 'delegations'] });
      toast.success(
        t('delegations.revoke_success', {
          module: t(`delegations.modules.${moduleKey}.label`),
        })
      );
    },
    onError: (err) => {
      setConfirmRevokeModule(null);
      if (isAxiosError(err) && err.response?.status === 403) {
        toast.error(t('delegations.error_forbidden'));
        return;
      }
      toast.error(getApiErrorMessage(err, t('delegations.error_revoke')));
    },
  });

  const byModule = new Map<ModuleKey, ModuleDelegation>(
    delegations.map((d) => [d.module_key, d])
  );

  const handleAssign = (moduleKey: ModuleKey, currentHolderId: number | null) => {
    const picked = selectedTeachers[moduleKey];
    const targetId = picked !== undefined && picked !== '' ? picked : currentHolderId;
    if (!targetId) {
      toast.error(t('delegations.select_teacher_required'));
      return;
    }
    assignMutation.mutate({ moduleKey, teacherId: Number(targetId) });
  };

  return (
    <div className="max-w-5xl mx-auto space-y-6 font-body text-[#0F172A] dark:text-[#F8FAFC]">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-[#E2E8F0] dark:border-[#253044] pb-4">
        <div className="flex items-start gap-3">
          <div className="p-2.5 rounded-xl bg-blue-50 dark:bg-blue-950/50 text-[#1769FF] dark:text-[#3B82F6] border border-blue-200/70 dark:border-blue-900/60">
            <ShieldCheck className="w-6 h-6" />
          </div>
          <div>
            <h1 className="font-heading text-2xl font-extrabold text-[#0F172A] dark:text-[#F8FAFC] tracking-tight">
              {t('delegations.title')}
            </h1>
            <p className="text-sm text-[#64748B] dark:text-[#94A3B8] mt-0.5">
              {t('delegations.subtitle')}
            </p>
          </div>
        </div>
      </div>

      {/* Info Banner */}
      <div className="rounded-xl border border-blue-200/70 dark:border-blue-900/50 bg-blue-50/60 dark:bg-blue-950/20 px-4 py-3 text-xs text-blue-900 dark:text-blue-200 flex items-start gap-2.5">
        <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5 text-[#1769FF] dark:text-[#3B82F6]" />
        <span>{t('delegations.rule_banner')}</span>
      </div>

      {/* Table */}
      <div className="bg-white dark:bg-[#10151F] rounded-2xl border border-[#E2E8F0] dark:border-[#253044] shadow-xs overflow-hidden">
        {loadingDelegations || loadingTeachers ? (
          <div className="flex items-center justify-center py-16 gap-2.5 text-sm text-[#64748B] dark:text-[#94A3B8]">
            <Loader2 className="w-5 h-5 animate-spin text-[#1769FF] dark:text-[#3B82F6]" />
            <span>{t('common.loading')}</span>
          </div>
        ) : delegationsError ? (
          <div className="flex items-center justify-center py-16 gap-2 text-sm text-rose-600 dark:text-rose-400">
            <AlertTriangle className="w-5 h-5" />
            <span>{t('delegations.load_error')}</span>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-[11px] font-bold uppercase tracking-wider text-[#64748B] dark:text-[#94A3B8]">
                  <th className="px-5 py-3.5">{t('delegations.col_module')}</th>
                  <th className="px-5 py-3.5">{t('delegations.col_holder')}</th>
                  <th className="px-5 py-3.5">{t('delegations.col_assigned_at')}</th>
                  <th className="px-5 py-3.5">{t('delegations.col_delegate_to')}</th>
                  <th className="px-5 py-3.5 text-right">{t('common.actions')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#253044] text-sm">
                {MODULE_ORDER.map((moduleKey) => {
                  const row = byModule.get(moduleKey);
                  const holder = row?.holder ?? null;
                  const currentValue =
                    selectedTeachers[moduleKey] !== undefined
                      ? selectedTeachers[moduleKey]
                      : holder?.id ?? '';
                  const isBusy =
                    (assignMutation.isPending &&
                      assignMutation.variables?.moduleKey === moduleKey) ||
                    (revokeMutation.isPending && revokeMutation.variables === moduleKey);

                  return (
                    <tr
                      key={moduleKey}
                      className="hover:bg-[#F8FAFC]/70 dark:hover:bg-[#161D29]/50 transition-colors"
                    >
                      <td className="px-5 py-4 align-middle">
                        <div className="font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                          {t(`delegations.modules.${moduleKey}.label`)}
                        </div>
                        <div className="text-xs text-[#64748B] dark:text-[#94A3B8] mt-0.5">
                          {t(`delegations.modules.${moduleKey}.desc`)}
                        </div>
                      </td>

                      <td className="px-5 py-4 align-middle">
                        {holder ? (
                          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900/60 text-emerald-700 dark:text-emerald-300 text-xs font-semibold">
                            <UserCheck className="w-3.5 h-3.5 shrink-0" />
                            <span>
                              {holder.name}
                              {holder.teacher_id ? ` (${holder.teacher_id})` : ''}
                            </span>
                          </div>
                        ) : (
                          <span className="text-xs text-[#94A3B8] dark:text-[#64748B] italic">
                            {t('delegations.unassigned')}
                          </span>
                        )}
                      </td>

                      <td className="px-5 py-4 align-middle text-xs text-[#64748B] dark:text-[#94A3B8]">
                        {holder ? (
                          <span className="inline-flex items-center gap-1.5">
                            <CalendarClock className="w-3.5 h-3.5" />
                            {new Date(holder.assigned_at).toLocaleDateString()}
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>

                      <td className="px-5 py-4 align-middle">
                        <select
                          aria-label={t(`delegations.modules.${moduleKey}.label`)}
                          value={currentValue}
                          onChange={(e) =>
                            setSelectedTeachers((prev) => ({
                              ...prev,
                              [moduleKey]: e.target.value ? Number(e.target.value) : '',
                            }))
                          }
                          disabled={isBusy}
                          className="w-full min-w-[200px] rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#161D29] px-3 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] focus:outline-none focus:ring-2 focus:ring-[#1769FF]"
                        >
                          <option value="">{t('delegations.select_teacher_placeholder')}</option>
                          {teachers.map((teacher) => (
                            <option key={teacher.id} value={teacher.id}>
                              {teacher.name}
                              {teacher.teacher_id ? ` (${teacher.teacher_id})` : ''}
                            </option>
                          ))}
                        </select>
                      </td>

                      <td className="px-5 py-4 align-middle text-right">
                        <div className="inline-flex items-center justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => handleAssign(moduleKey, holder?.id ?? null)}
                            disabled={isBusy || !currentValue}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold text-white bg-[#1769FF] hover:bg-[#0F5AE6] dark:bg-[#3B82F6] dark:hover:bg-[#2563EB] disabled:opacity-50 cursor-pointer transition-colors"
                          >
                            {isBusy &&
                            assignMutation.isPending &&
                            assignMutation.variables?.moduleKey === moduleKey ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : null}
                            <span>
                              {holder ? t('delegations.btn_change') : t('delegations.btn_assign')}
                            </span>
                          </button>

                          {holder && (
                            <button
                              type="button"
                              onClick={() => setConfirmRevokeModule(moduleKey)}
                              disabled={isBusy}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs font-bold border border-rose-200 dark:border-rose-900/60 bg-rose-50 dark:bg-rose-950/30 text-rose-600 dark:text-rose-400 hover:bg-rose-100 dark:hover:bg-rose-950/60 disabled:opacity-50 cursor-pointer transition-colors"
                            >
                              <UserX className="w-3.5 h-3.5" />
                              <span>{t('delegations.btn_revoke')}</span>
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Revoke Confirmation Modal */}
      {confirmRevokeModule && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-xs p-4">
          <div className="w-full max-w-md rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] shadow-2xl p-6 space-y-4">
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-rose-50 dark:bg-rose-950/40 text-rose-600 dark:text-rose-400">
                  <AlertTriangle className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-heading font-bold text-base text-[#0F172A] dark:text-[#F8FAFC]">
                    {t('delegations.revoke_confirm_title')}
                  </h3>
                  <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                    {t(`delegations.modules.${confirmRevokeModule}.label`)}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setConfirmRevokeModule(null)}
                className="p-1 text-[#64748B] hover:text-[#0F172A] dark:hover:text-[#F8FAFC] rounded-lg cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <p className="text-xs text-[#64748B] dark:text-[#94A3B8] leading-relaxed">
              {t('delegations.revoke_confirm_desc', {
                module: t(`delegations.modules.${confirmRevokeModule}.label`),
              })}
            </p>

            <div className="flex items-center justify-end gap-2.5 pt-2">
              <button
                type="button"
                onClick={() => setConfirmRevokeModule(null)}
                disabled={revokeMutation.isPending}
                className="px-4 py-2 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-xs font-semibold text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC] cursor-pointer"
              >
                {t('common.cancel')}
              </button>
              <button
                type="button"
                onClick={() => revokeMutation.mutate(confirmRevokeModule)}
                disabled={revokeMutation.isPending}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-bold text-white bg-rose-600 hover:bg-rose-700 disabled:opacity-50 cursor-pointer"
              >
                {revokeMutation.isPending && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                <span>{t('delegations.btn_confirm_revoke')}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default TaskDelegations;
