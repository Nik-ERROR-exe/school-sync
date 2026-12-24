import React, { useState, useEffect } from 'react';
import { Link, useRouterState } from '@tanstack/react-router';
import { useTranslation } from 'react-i18next';
import { useAuth, type ModuleKey } from '../context/AuthContext';
import api from '../api';
import schoolLogo from '../assets/school_logo.png';
import {
  LayoutDashboard,
  FileSpreadsheet,
  Clock,
  ArrowUpCircle,
  LogOut,
  X,
  GraduationCap,
  Users,
  UserCircle,
  UserMinus,
  Layers,
  UsersRound,
  CalendarCheck,
  BookCheck,
  Settings,
  UserCheck,
  ShieldCheck,
} from 'lucide-react';

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  roles: string[];
  moduleKey?: ModuleKey;
  isPendingTarget?: boolean;
}

interface NavSection {
  title: string;
  items: NavItem[];
}

const Sidebar: React.FC = () => {
  const { t } = useTranslation();
  const { user, can, logout } = useAuth();
  const routerState = useRouterState();
  const [isOpen, setIsOpen] = useState(false);
  const [pendingCount, setPendingCount] = useState(0);

  useEffect(() => {
    const handleToggle = () => setIsOpen(prev => !prev);
    window.addEventListener('toggle-sidebar', handleToggle);
    return () => window.removeEventListener('toggle-sidebar', handleToggle);
  }, []);

  // Close sidebar on path change (useful on mobile drawer)
  useEffect(() => {
    setIsOpen(false);
  }, [routerState.location.pathname]);

  // Fetch pending count for admin or TEACHERS delegate
  const canViewPendingTeachers = user?.role === 'ADMIN' || can('TEACHERS');
  useEffect(() => {
    if (!canViewPendingTeachers) return;
    const fetchPendingCount = async () => {
      try {
        const res = await api.get('/admin/teachers/pending');
        setPendingCount(res.data.length);
      } catch {
        setPendingCount(0);
      }
    };
    fetchPendingCount();
    // Re-fetch every 60 seconds
    const interval = setInterval(fetchPendingCount, 60000);
    return () => clearInterval(interval);
  }, [canViewPendingTeachers]);

  // Standalone top item
  const dashboardItem: NavItem = {
    to: '/dashboard',
    label: t('common.dashboard') || 'Dashboard',
    icon: LayoutDashboard,
    roles: ['ADMIN', 'TEACHER'],
  };

  // Grouped Navigation Sections
  const navSections: NavSection[] = [
    {
      title: 'RESULT',
      items: [
        // ADMIN / Delegate: Review Results
        {
          to: '/admin/results',
          label: 'Review Results',
          icon: BookCheck,
          roles: ['ADMIN'],
          moduleKey: 'RESULTS_REVIEW',
        },
        // TEACHER: Results Entry
        {
          to: '/teacher/results-entry',
          label: 'Enter Results',
          icon: FileSpreadsheet,
          roles: ['TEACHER'],
        },
      ],
    },
    {
      title: 'TIMETABLE',
      items: [
        {
          to: '/timetable',
          label: t('common.timetable') || 'Timetable',
          icon: Clock,
          roles: ['ADMIN', 'TEACHER'],
        },
        // Delegate-only: Timetable Management (ADMIN already uses /timetable)
        {
          to: '/timetable/manage',
          label: t('delegations.timetable_manage') || 'Timetable Management',
          icon: Clock,
          roles: [],
          moduleKey: 'TIMETABLE',
        },
        // ADMIN / Delegate: Substitute Management
        {
          to: '/admin/substitute',
          label: 'Substitute Mgmt',
          icon: UserMinus,
          roles: ['ADMIN'],
          moduleKey: 'SUBSTITUTE',
        },
        // TEACHER: My Substitutions
        {
          to: '/teacher/substitute',
          label: 'My Substitutions',
          icon: CalendarCheck,
          roles: ['TEACHER'],
        },
      ],
    },
    {
      title: 'MANAGE',
      items: [
        // Admin / Delegate: Student Management
        {
          to: '/admin/students',
          label: 'Students',
          icon: Users,
          roles: ['ADMIN'],
          moduleKey: 'STUDENTS',
        },
        // Admin / Delegate: All Teachers (carries the visual pending approval indicator dot)
        {
          to: '/admin/teachers',
          label: 'All Teachers',
          icon: UsersRound,
          roles: ['ADMIN'],
          moduleKey: 'TEACHERS',
          isPendingTarget: true,
        },
        // Admin / Delegate: Class-Subject Mapping
        {
          to: '/admin/class-subject-mapping',
          label: 'Class-Subject',
          icon: Layers,
          roles: ['ADMIN'],
          moduleKey: 'SUBJECTS',
        },
        // Admin / Delegate: Result Rulebook Wizard
        {
          to: '/admin/result-schemes',
          label: t('rulebook.nav_title') || 'Result rulebooks',
          icon: Settings,
          roles: ['ADMIN'],
          moduleKey: 'RULEBOOKS',
        },
        // Admin / Delegate: Class Management
        {
          to: '/admin/class-management',
          label: 'Class Management',
          icon: GraduationCap,
          roles: ['ADMIN'],
          moduleKey: 'CLASSES',
        },
        // Admin / Delegate: Class Teacher Assignment
        {
          to: '/admin/class-teacher-assignment',
          label: 'Class Teachers',
          icon: UserCheck,
          roles: ['ADMIN'],
          moduleKey: 'CLASS_TEACHERS',
        },
        // Admin / Delegate: Student Promotion
        {
          to: '/promotion',
          label: 'Student Promotion',
          icon: ArrowUpCircle,
          roles: ['ADMIN'],
          moduleKey: 'PROMOTION',
        },
        // Admin Only: Task Delegations (never delegable)
        {
          to: '/admin/delegations',
          label: t('delegations.nav_title') || 'Task Delegations',
          icon: ShieldCheck,
          roles: ['ADMIN'],
        },
      ],
    },
  ];

  // After-sections item
  const profileItem: NavItem = {
    to: '/teacher/profile',
    label: 'My Profile',
    icon: UserCircle,
    roles: ['TEACHER', 'ADMIN'],
  };

  const activePath = routerState.location.pathname;

  const renderNavLink = (item: NavItem) => {
    const Icon = item.icon;
    const isActive = activePath === item.to;

    return (
      <Link
        key={item.to}
        to={item.to}
        className={`
          sidebar-nav-item flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-xl text-xs font-semibold
          focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1769FF] focus-visible:ring-inset
          ${
            isActive
              ? 'bg-[#1769FF] dark:bg-[#3B82F6] text-white shadow-md shadow-blue-500/20'
              : 'text-[#64748B] dark:text-[#94A3B8] hover:bg-[#F1F5F9] dark:hover:bg-[#161D29] hover:text-[#0F172A] dark:hover:text-[#F8FAFC]'
          }
        `}
      >
        <div className="flex items-center gap-3 min-w-0">
          <Icon
            className={`h-4 w-4 shrink-0 transition-transform duration-200 ${
              isActive
                ? 'text-white'
                : 'text-[#64748B] dark:text-[#94A3B8] group-hover:scale-110'
            }`}
          />
          <span className="truncate">{item.label}</span>
        </div>

        {/* Small, subtle professional green pending indicator dot beside/near "All Teachers" */}
        {item.isPendingTarget && pendingCount > 0 && (
          <span
            className="pending-notification-dot h-2 w-2 shrink-0 rounded-full bg-[#22c55e]"
            title={`${pendingCount} pending teacher approval${pendingCount > 1 ? 's' : ''}`}
            aria-label={`${pendingCount} pending teacher approval${pendingCount > 1 ? 's' : ''}`}
          />
        )}
      </Link>
    );
  };

  return (
    <>
      {/* Mobile Drawer Overlay */}
      {isOpen && (
        <div
          className="fixed inset-0 z-40 bg-slate-900/60 backdrop-blur-xs md:hidden"
          onClick={() => setIsOpen(false)}
        />
      )}

      {/* Sidebar Container */}
      <aside
        className={`
        fixed inset-y-0 left-0 z-50 flex w-64 flex-col bg-white dark:bg-[#10151F] text-[#0F172A] dark:text-[#F8FAFC] transition-transform duration-300 ease-in-out md:static md:translate-x-0 border-r border-[#E2E8F0] dark:border-[#253044] shadow-md
        ${isOpen ? 'translate-x-0' : '-translate-x-full'}
      `}
      >
        {/* 🏫 SIDEBAR HEADER */}
        <div className="flex flex-col pt-5 pb-4 px-4 border-b border-[#E2E8F0] dark:border-[#253044]">
          <div className="flex items-center justify-between">
            <Link to="/dashboard" className="group flex items-center gap-3">
              {/* 40px x 40px School Emblem Logo */}
              <div className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#F8FAFC] dark:bg-[#161D29] border border-[#E2E8F0] dark:border-[#253044] p-1 transition-transform duration-300 group-hover:scale-105 shadow-xs">
                <img
                  src={schoolLogo}
                  alt="Amarkor Vidyalaya Emblem"
                  className="h-full w-full object-contain"
                />
              </div>

              {/* School Name & Subtitle */}
              <div className="flex flex-col min-w-0">
                <span className="font-heading text-[17px] font-bold text-[#0F172A] dark:text-[#F8FAFC] tracking-tight truncate leading-tight group-hover:text-[#1769FF] dark:group-hover:text-[#3B82F6] transition-colors">
                  Amarkor Vidyalaya
                </span>
                <span className="text-[12px] text-[#64748B] dark:text-[#94A3B8] font-medium tracking-wide truncate">
                  Bhandup West
                </span>
              </div>
            </Link>

            {/* Mobile Close Button */}
            <button
              onClick={() => setIsOpen(false)}
              className="rounded-lg p-1.5 text-[#64748B] dark:text-[#94A3B8] hover:bg-[#F8FAFC] dark:hover:bg-[#161D29] hover:text-[#0F172A] dark:hover:text-[#F8FAFC] transition-all duration-150 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1769FF] md:hidden"
              aria-label="Close sidebar"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Sidebar Navigation */}
        <nav className="flex-1 space-y-0.5 px-3 py-4 overflow-y-auto">
          {/* 1. Standalone Dashboard */}
          {user && dashboardItem.roles.includes(user.role) && renderNavLink(dashboardItem)}

          {/* 2. Grouped Sections (RESULT, TIMETABLE, MANAGE) */}
          {navSections.map((section, idx) => {
            const visibleItems = section.items.filter(
              item => user && item.roles.includes(user.role)
            );
            if (visibleItems.length === 0) return null;

            return (
              <div key={section.title || idx} className="pt-2">
                {/* Subtle Divider Line */}
                <div className="mx-1 mb-2 border-t border-[#E2E8F0] dark:border-[#253044]" />

                {/* Section Header */}
                <div className="px-3.5 pb-1.5 text-[10px] font-bold uppercase tracking-wider text-[#94A3B8] dark:text-[#64748B] select-none">
                  {section.title}
                </div>

                {/* Section Items */}
                <div className="space-y-0.5">
                  {visibleItems.map(renderNavLink)}
                </div>
              </div>
            );
          })}

          {/* 2b. Delegated tasks group (for non-admin teachers holding delegated modules) */}
          {user && user.role !== 'ADMIN' && (() => {
            const delegatedItems = navSections
              .flatMap((s) => s.items)
              .filter(
                (item) =>
                  !item.roles.includes(user.role) &&
                  item.moduleKey !== undefined &&
                  can(item.moduleKey)
              );
            if (delegatedItems.length === 0) return null;
            return (
              <div className="pt-2">
                <div className="mx-1 mb-2 border-t border-[#E2E8F0] dark:border-[#253044]" />
                <div className="px-3.5 pb-1.5 text-[10px] font-bold uppercase tracking-wider text-[#94A3B8] dark:text-[#64748B] select-none">
                  {t('delegations.sidebar_group') || 'Delegated tasks'}
                </div>
                <div className="space-y-0.5">
                  {delegatedItems.map(renderNavLink)}
                </div>
              </div>
            );
          })()}

          {/* 3. After the Sections: My Profile */}
          {user && profileItem.roles.includes(user.role) && (
            <div className="pt-2">
              <div className="mx-1 mb-2 border-t border-[#E2E8F0] dark:border-[#253044]" />
              <div className="space-y-0.5">
                {renderNavLink(profileItem)}
              </div>
            </div>
          )}
        </nav>

        {/* User Profile & Logout Section (Preserved unchanged) */}
        {user && (
          <div className="border-t border-[#E2E8F0] dark:border-[#253044] p-3.5 bg-[#F8FAFC]/50 dark:bg-[#10151F]">
            <div className="flex items-center gap-3 px-1 py-1">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-blue-50 dark:bg-[#161D29] font-heading text-xs font-bold text-[#1769FF] dark:text-[#3B82F6] border border-[#E2E8F0] dark:border-[#253044] shadow-xs">
                {user.name.charAt(0)}
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-xs font-bold text-[#0F172A] dark:text-[#F8FAFC] truncate leading-snug">
                  {user.name}
                </p>
                <p className="text-[10px] text-[#64748B] dark:text-[#94A3B8] truncate mb-0.5">
                  {user.email}
                </p>
                <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[9px] font-extrabold bg-blue-50 dark:bg-blue-950/60 text-[#1769FF] dark:text-[#3B82F6] border border-blue-200 dark:border-blue-800/60 uppercase tracking-wider">
                  {user.role}
                </span>
              </div>
            </div>
            <button
              onClick={logout}
              className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl bg-white dark:bg-[#161D29] hover:bg-red-50 dark:hover:bg-red-950/30 border border-[#E2E8F0] dark:border-[#253044] hover:border-red-200 dark:hover:border-red-900/40 px-3 py-2 text-xs font-bold text-[#64748B] dark:text-[#94A3B8] hover:text-red-600 dark:hover:text-red-400 transition-all duration-200 active:scale-[.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-400 cursor-pointer"
            >
              <LogOut className="h-3.5 w-3.5 transition-transform duration-200 group-hover:translate-x-0.5" />
              <span>{t('common.logout')}</span>
            </button>
          </div>
        )}
      </aside>
    </>
  );
};

export default Sidebar;