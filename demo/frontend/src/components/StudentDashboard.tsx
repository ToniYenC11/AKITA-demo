import React, { useState, useEffect } from 'react';
import { User, PrinterStatus, PrintJob } from '../types';
import { safeFetchJson } from '../lib/api';
import { LibraryDocument } from '../lib/akita';
import { useLibrary } from '../lib/useLibrary';
import { ProfileTab } from './ProfileTab';
import { PrinterTelemetryCard } from './PrinterTelemetryCard';
import { PrintModal } from './PrintModal';
import { LibraryNotice } from './LibraryNotice';
import { ChatView } from './ChatView';
import { Chat } from '../lib/useChat';
import { count } from '../lib/format';
import {
  Search,
  User as UserIcon,
  Bookmark,
  Printer,
  Settings,
  LogOut,
  FileText,
  Calendar,
  Cpu,
  Layers,
  MessageSquare,
} from 'lucide-react';

interface StudentDashboardProps {
  user: User;
  printerStatus: PrinterStatus;
  chat: Chat;
  onLogout: () => void;
  onUpdateProfile: (updated: Partial<User>) => Promise<void>;
  onRefillPaper: () => Promise<void>;
  onToggleConnection: () => Promise<void>;
  onConfirmPrint: (doc: LibraryDocument, bookmarkAlso: boolean) => Promise<void>;
}

export const StudentDashboard: React.FC<StudentDashboardProps> = ({
  user,
  printerStatus,
  chat,
  onLogout,
  onUpdateProfile,
  onRefillPaper,
  onToggleConnection,
  onConfirmPrint,
}) => {
  const [activeTab, setActiveTab] = useState<'search' | 'chat' | 'profile' | 'bookmarks' | 'prints' | 'printer' | 'settings'>('search');

  // Library & Title Filter State
  const library = useLibrary();
  const [searchQuery, setSearchQuery] = useState('');
  const documents = library.documents ?? [];
  const filtered = documents.filter((d) => d.title.toLowerCase().includes(searchQuery.trim().toLowerCase()));

  // User saved states
  const [bookmarkIds, setBookmarkIds] = useState<string[]>([]);
  const [printLogs, setPrintLogs] = useState<PrintJob[]>([]);
  const bookmarks = documents.filter((d) => bookmarkIds.includes(d.id));

  // Print Modal trigger state
  const [printModalTarget, setPrintModalTarget] = useState<LibraryDocument | null>(null);

  // Load User Data
  const loadUserData = async () => {
    const [bmData, printData] = await Promise.all([
      safeFetchJson(`/api/user/${user.id}/bookmarks`),
      safeFetchJson(`/api/user/${user.id}/prints`),
    ]);
    if (bmData && bmData.bookmarks) setBookmarkIds(bmData.bookmarks);
    if (printData && printData.prints) setPrintLogs(printData.prints);
  };

  useEffect(() => {
    loadUserData();
  }, [user.id]);

  // Bookmark Toggle Action
  const handleToggleBookmark = async (docId: string) => {
    if (bookmarkIds.includes(docId)) {
      await safeFetchJson(`/api/user/${user.id}/bookmarks/${docId}`, { method: 'DELETE' });
    } else {
      await safeFetchJson(`/api/user/${user.id}/bookmarks`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ manuscriptId: docId }),
      });
    }
    loadUserData();
  };

  const chatOpen = activeTab === 'chat';
  return (
    <div className={`bg-slate-950 text-slate-100 flex flex-col md:flex-row ${activeTab === 'chat' ? 'h-[calc(100dvh-65px)] overflow-hidden' : 'min-h-screen'}`}>
      
      {/* LEFT SIDEBAR NAVIGATION */}
      <aside className={`w-full md:w-64 bg-slate-900 border-r border-slate-800 p-4 shrink-0 flex flex-col justify-between ${chatOpen ? 'max-md:p-2' : ''}`}>
        <div className="space-y-6">
          
          {/* Student Profile Quick Tile */}
          <div 
            onClick={() => setActiveTab('profile')}
            className={`p-3 bg-slate-950 border border-slate-800 rounded-2xl hover:border-indigo-500/50 cursor-pointer transition-all flex items-center space-x-3 group shadow-md ${chatOpen ? 'max-md:hidden' : ''}`}
          >
            <div className="w-10 h-10 rounded-xl bg-indigo-500/10 border border-indigo-500/30 text-indigo-400 flex items-center justify-center font-black text-sm shrink-0 group-hover:bg-indigo-600 group-hover:text-white transition-colors">
              <UserIcon className="w-5 h-5" />
            </div>
            <div className="overflow-hidden">
              <h4 className="text-xs font-black text-white group-hover:text-indigo-300 truncate">
                {user.fullName}
              </h4>
              <p className="text-[10px] font-mono text-slate-400 truncate">
                #{user.studentNumber || user.username}
              </p>
            </div>
          </div>

          {/* Navigation Items */}
          <nav className={`space-y-1.5 text-xs font-extrabold uppercase tracking-wider ${chatOpen ? 'max-md:flex max-md:gap-1.5 max-md:space-y-0 max-md:overflow-x-auto max-md:[&>button]:w-auto max-md:[&>button]:shrink-0 max-md:[&>button]:whitespace-nowrap' : ''}`}>
            <button
              onClick={() => setActiveTab('search')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeTab === 'search'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <Search className="w-4 h-4" />
              <span>Search Manuscripts</span>
            </button>

            <button
              onClick={() => setActiveTab('chat')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeTab === 'chat'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <MessageSquare className="w-4 h-4" />
              <span>Chat</span>
            </button>

            <button
              onClick={() => setActiveTab('profile')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeTab === 'profile'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <UserIcon className="w-4 h-4" />
              <span>Profile</span>
            </button>

            <button
              onClick={() => setActiveTab('bookmarks')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center justify-between transition-all ${
                activeTab === 'bookmarks'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <div className="flex items-center space-x-3">
                <Bookmark className="w-4 h-4" />
                <span>Bookmarks</span>
              </div>
              {bookmarks.length > 0 && (
                <span className="px-2 py-0.5 text-[10px] font-black rounded-full bg-indigo-500/20 text-indigo-200 border border-indigo-500/30">
                  {bookmarks.length}
                </span>
              )}
            </button>

            <button
              onClick={() => setActiveTab('prints')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeTab === 'prints'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <Printer className="w-4 h-4" />
              <span>Printed Manuscripts</span>
            </button>

            <button
              onClick={() => setActiveTab('printer')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center justify-between transition-all ${
                activeTab === 'printer'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <div className="flex items-center space-x-3">
                <Cpu className="w-4 h-4" />
                <span>Printer Telemetry</span>
              </div>
              <span className={`w-2.5 h-2.5 rounded-full ${printerStatus.isConnected ? 'bg-emerald-400' : 'bg-amber-400'}`} />
            </button>

            <button
              onClick={() => setActiveTab('settings')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeTab === 'settings'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <Settings className="w-4 h-4" />
              <span>Kiosk Settings</span>
            </button>
          </nav>
        </div>

        {/* Logout Button */}
        <div className={`pt-4 border-t border-slate-800 ${chatOpen ? 'max-md:hidden' : ''}`}>
          <button
            onClick={onLogout}
            className="w-full px-3.5 py-3 bg-slate-950 hover:bg-red-500/10 hover:text-red-400 border border-slate-800 text-slate-400 font-bold text-xs uppercase tracking-wider rounded-xl transition-all flex items-center justify-center space-x-2"
          >
            <LogOut className="w-4 h-4" />
            <span>Logout Kiosk</span>
          </button>
        </div>
      </aside>

      {/* MAIN CONTENT AREA */}
      <main className={activeTab === 'chat' ? 'flex-1 min-w-0 min-h-0 flex flex-col' : 'flex-1 p-4 sm:p-6 lg:p-8 overflow-y-auto'}>

        {activeTab === 'chat' ? (
          <ChatView {...chat} />
        ) : activeTab === 'search' ? (

          /* VIEW 1: LIBRARY DASHBOARD (BOLD TYPOGRAPHY STYLE) */
          <div className="space-y-6 max-w-5xl mx-auto">

            {/* TOP TITLE FILTER BAR */}
            <div className="bg-slate-900 border border-slate-800 rounded-3xl p-6 sm:p-8 shadow-2xl space-y-5">

              <div className="space-y-1">
                <span className="text-xs font-bold text-indigo-400 tracking-tighter uppercase italic block">
                  GRID-POWERED HPC ACCESS
                </span>
                <h2 className="text-3xl sm:text-4xl font-black text-white tracking-tight uppercase italic leading-none">
                  RESEARCH LITERATURE KIOSK
                </h2>
              </div>

              <div className="relative pt-2">
                <div className="absolute inset-y-0 left-0 pl-4 pt-2 flex items-center pointer-events-none">
                  <Search className="w-5 h-5 text-indigo-400" />
                </div>
                <input
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  aria-label="Filter manuscripts by title"
                  placeholder="Filter by title (e.g. quantum)"
                  className="block w-full pl-12 pr-4 py-4 bg-slate-950 border-2 border-slate-800 focus:border-indigo-500 rounded-2xl text-slate-100 font-bold text-sm sm:text-base placeholder-slate-500 focus:outline-none shadow-inner"
                />
              </div>

            </div>

            {/* Library Results Metadata Bar */}
            {documents.length > 0 && (
              <div className="text-xs text-slate-400 px-1 font-bold">
                Showing <strong className="text-white font-black">{filtered.length}</strong> of{' '}
                <strong className="text-white font-black">{documents.length}</strong> manuscripts
              </div>
            )}

            {/* Manuscripts List */}
            {documents.length === 0 ? (
              <LibraryNotice library={library} />
            ) : filtered.length === 0 ? (
              <div className="text-center py-12 px-6 bg-slate-900 border border-slate-800 rounded-3xl space-y-4">
                <p className="text-sm text-slate-400 font-bold">No title matches "{searchQuery.trim()}".</p>
                <button
                  onClick={() => setSearchQuery('')}
                  className="px-4 py-2.5 bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-bold uppercase tracking-wider rounded-xl transition-all"
                >
                  Clear Title Filter
                </button>
              </div>
            ) : (
              <div className="space-y-4">
                {filtered.map((doc) => {
                  const isBookmarked = bookmarkIds.includes(doc.id);
                  return (
                    <div
                      key={doc.id}
                      className="bg-slate-900 border border-slate-800 hover:border-indigo-500/50 rounded-3xl p-6 transition-all shadow-xl group space-y-3"
                    >
                      <div className="flex items-start justify-between gap-4">
                        <div className="space-y-1.5 min-w-0">
                          <span className="text-[11px] text-slate-400 flex items-center gap-1 font-mono">
                            <Calendar className="w-3 h-3" /> Added {new Date(doc.added_at).toLocaleDateString()}
                          </span>

                          <h3 className="text-lg font-black text-white group-hover:text-indigo-300 transition-colors leading-tight uppercase italic break-words">
                            {doc.title}
                          </h3>

                          <p className="text-xs text-slate-400 font-mono truncate">{doc.filename}</p>
                        </div>

                        {/* Quick Bookmark Toggle Icon */}
                        <button
                          onClick={() => handleToggleBookmark(doc.id)}
                          aria-pressed={isBookmarked}
                          className={`p-2.5 rounded-xl transition-colors shrink-0 ${
                            isBookmarked
                              ? 'bg-indigo-600 text-white shadow-md'
                              : 'bg-slate-800 text-slate-400 hover:text-white'
                          }`}
                          title={isBookmarked ? 'Remove Bookmark' : 'Bookmark Manuscript'}
                          aria-label={isBookmarked ? 'Remove bookmark' : 'Bookmark manuscript'}
                        >
                          <Bookmark className="w-4 h-4" />
                        </button>
                      </div>

                      {/* Card Actions Footer */}
                      <div className="flex items-center justify-between pt-3 border-t border-slate-800/80 text-xs">
                        <div className="flex items-center space-x-4 text-slate-400 text-[11px] font-medium">
                          <span className="flex items-center gap-1">
                            <FileText className="w-3.5 h-3.5" /> {count(doc.pages, "page")}
                          </span>
                          <span className="flex items-center gap-1">
                            <Layers className="w-3.5 h-3.5 text-indigo-400" /> {count(doc.chunks, "passage")}
                          </span>
                        </div>

                        <button
                          onClick={() => setPrintModalTarget(doc)}
                          className="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-black uppercase tracking-wider rounded-xl transition-all shadow-md flex items-center space-x-1.5"
                        >
                          <Printer className="w-3.5 h-3.5" />
                          <span>Print</span>
                        </button>
                      </div>

                    </div>
                  );
                })}
              </div>
            )}

          </div>
        ) : activeTab === 'profile' ? (

          /* VIEW 2: PROFILE TAB */
          <ProfileTab
            user={user}
            onUpdateProfile={onUpdateProfile}
          />
        ) : activeTab === 'bookmarks' ? (

          /* VIEW 3: BOOKMARKS */
          <div className="space-y-6 max-w-5xl mx-auto">
            <h2 className="text-xl font-black text-white uppercase italic flex items-center gap-2">
              <Bookmark className="w-5 h-5 text-indigo-400" /> Bookmarked Research Manuscripts
            </h2>

            {documents.length === 0 && (library.error || !library.documents) ? (
              <LibraryNotice library={library} />
            ) : bookmarks.length === 0 ? (
              <div className="text-center py-12 bg-slate-900 border border-slate-800 rounded-3xl text-slate-400 text-sm font-bold">
                No bookmarked manuscripts yet. Click the bookmark icon on any manuscript to save it here.
              </div>
            ) : (
              <div className="space-y-4">
                {bookmarks.map((doc) => (
                  <div
                    key={doc.id}
                    className="p-6 bg-slate-900 border border-slate-800 rounded-3xl flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 shadow-xl"
                  >
                    <div className="min-w-0">
                      <h3 className="text-base font-black text-white uppercase italic break-words">
                        {doc.title}
                      </h3>
                      <p className="text-xs text-slate-400 mt-1 font-mono truncate">
                        {doc.filename} • {count(doc.pages, "page")}
                      </p>
                    </div>

                    <div className="flex items-center space-x-2 shrink-0">
                      <button
                        onClick={() => setPrintModalTarget(doc)}
                        className="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-black uppercase tracking-wider rounded-xl shadow-md flex items-center space-x-1.5"
                      >
                        <Printer className="w-3.5 h-3.5" />
                        <span>Print</span>
                      </button>
                      <button
                        onClick={() => handleToggleBookmark(doc.id)}
                        className="px-3 py-2 bg-slate-800 hover:bg-slate-700 text-red-400 text-xs font-bold rounded-xl"
                      >
                        Remove
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : activeTab === 'prints' ? (
          
          /* VIEW 4: PRINT LOGS */
          <div className="space-y-6 max-w-5xl mx-auto">
            <h2 className="text-xl font-black text-white uppercase italic flex items-center gap-2">
              <Printer className="w-5 h-5 text-indigo-400" /> Printed Manuscripts Log
            </h2>

            {printLogs.length === 0 ? (
              <div className="text-center py-12 bg-slate-900 border border-slate-800 rounded-3xl text-slate-400 text-sm font-bold">
                You haven't printed any manuscripts yet.
              </div>
            ) : (
              <div className="space-y-3">
                {printLogs.map((job) => (
                  <div
                    key={job.id}
                    className="p-4 bg-slate-900 border border-slate-800 rounded-2xl flex items-center justify-between shadow-md"
                  >
                    <div>
                      <h4 className="text-sm font-black text-white uppercase italic">{job.manuscriptTitle}</h4>
                      <p className="text-xs text-slate-400 font-mono">
                        Job ID: #{job.id} • {count(job.pages, "Page")} Printed
                      </p>
                    </div>
                    <div className="text-right">
                      <span className="px-3 py-1 bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 text-xs font-black rounded-full uppercase tracking-wider">
                        {job.status}
                      </span>
                      <p className="text-[11px] text-slate-500 font-mono mt-1">
                        {new Date(job.timestamp).toLocaleTimeString()}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : activeTab === 'printer' ? (
          
          /* VIEW 5: PRINTER TELEMETRY CARD */
          <div className="max-w-5xl mx-auto">
            <PrinterTelemetryCard
              status={printerStatus}
              onRefillPaper={onRefillPaper}
              onToggleConnection={onToggleConnection}
            />
          </div>
        ) : (
          
          /* VIEW 6: KIOSK SETTINGS */
          <div className="space-y-6 max-w-4xl mx-auto">
            <h2 className="text-xl font-black text-white uppercase italic flex items-center gap-2">
              <Settings className="w-5 h-5 text-indigo-400" /> Kiosk Settings
            </h2>

            <div className="bg-slate-900 border border-slate-800 rounded-3xl p-6 sm:p-8 space-y-6 shadow-2xl">
              <div className="flex items-center justify-between">
                <div>
                  <h4 className="text-sm font-black text-white uppercase tracking-wider">Automatic Logout Timeout</h4>
                  <p className="text-xs text-slate-400 font-medium">Automatically ends kiosk session after 10 minutes of inactivity.</p>
                </div>
                <span className="text-xs font-mono font-bold text-slate-200 bg-slate-950 px-3.5 py-1.5 rounded-xl border border-slate-800">
                  10 Minutes
                </span>
              </div>
            </div>
          </div>
        )}

      </main>

      {/* PRINT CONFIRMATION MODAL */}
      {printModalTarget && (
        <PrintModal
          doc={printModalTarget}
          printerStatus={printerStatus}
          includeBookmark={false}
          onClose={() => setPrintModalTarget(null)}
          onConfirmPrint={async (doc, bkmk) => {
            await onConfirmPrint(doc, bkmk);
            loadUserData();
          }}
        />
      )}

    </div>
  );
};
