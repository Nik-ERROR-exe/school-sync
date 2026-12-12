import React from 'react';
import { AlertTriangle, RotateCw } from 'lucide-react';

interface ResultErrorBoundaryProps {
  children: React.ReactNode;
}

interface ResultErrorBoundaryState {
  hasError: boolean;
  errorMessage: string;
}

class ResultErrorBoundary extends React.Component<
  ResultErrorBoundaryProps,
  ResultErrorBoundaryState
> {
  constructor(props: ResultErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, errorMessage: '' };
  }

  static getDerivedStateFromError(error: unknown): ResultErrorBoundaryState {
    const msg =
      error instanceof Error && error.message
        ? error.message
        : 'An unexpected error occurred while displaying results.';
    return { hasError: true, errorMessage: msg };
  }

  componentDidCatch(error: unknown, info: React.ErrorInfo): void {
    console.error('Result page error boundary caught an error:', error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="rounded-2xl border border-red-200 dark:border-red-900/50 bg-white dark:bg-[#10151F] p-8 text-center shadow-sm max-w-lg mx-auto my-10 space-y-4">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900/50 text-red-600 dark:text-red-400 mx-auto">
            <AlertTriangle className="w-6 h-6" />
          </div>
          <h2 className="font-heading text-lg font-bold text-[#0F172A] dark:text-[#F8FAFC]">
            Something went wrong
          </h2>
          <p className="text-xs md:text-sm text-[#475569] dark:text-[#94A3B8]">
            {this.state.errorMessage}
          </p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="inline-flex items-center gap-2 h-10 px-4 rounded-xl bg-[#1769FF] text-white text-xs font-bold hover:bg-blue-700"
          >
            <RotateCw className="w-4 h-4" />
            Reload
          </button>
        </div>
      );
    }

    return this.props.children;
  }
}

export default ResultErrorBoundary;
