import React from 'react';
import { AlertCircle, FileText, RefreshCw } from 'lucide-react';
import { Library } from '../lib/useLibrary';

interface LibraryNoticeProps {
  library: Library;
  emptyHint?: string;
}

// Loading, error, or empty state of the library.
export const LibraryNotice: React.FC<LibraryNoticeProps> = ({ library, emptyHint }) => {
  if (library.error) {
    return (
      <div role="alert" className="text-center py-16 px-6 bg-slate-900 border border-red-500/30 rounded-3xl space-y-4 shadow-xl">
        <div className="mx-auto w-14 h-14 bg-red-500/10 border border-red-500/30 rounded-2xl flex items-center justify-center text-red-400">
          <AlertCircle className="w-7 h-7" />
        </div>
        <p className="text-sm text-red-300 font-bold max-w-md mx-auto">{library.error}</p>
        <button
          type="button"
          onClick={library.reload}
          className="px-5 py-2.5 bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-black uppercase tracking-wider rounded-xl transition-all shadow-lg shadow-indigo-600/30 inline-flex items-center space-x-2"
        >
          <RefreshCw className="w-4 h-4" />
          <span>Try again</span>
        </button>
      </div>
    );
  }

  if (!library.documents) {
    return (
      <div className="text-center py-12 text-slate-500 text-sm font-bold" role="status">
        Loading the library...
      </div>
    );
  }

  return (
    <div className="text-center py-16 px-6 bg-slate-900 border border-slate-800 rounded-3xl space-y-4 shadow-xl">
      <div className="mx-auto w-14 h-14 bg-indigo-500/10 border border-indigo-500/30 rounded-2xl flex items-center justify-center text-indigo-400">
        <FileText className="w-7 h-7" />
      </div>
      <div className="space-y-1">
        <h3 className="text-base font-black text-white uppercase italic">The library is empty.</h3>
        {emptyHint && <p className="text-xs text-slate-400 max-w-md mx-auto">{emptyHint}</p>}
      </div>
    </div>
  );
};
