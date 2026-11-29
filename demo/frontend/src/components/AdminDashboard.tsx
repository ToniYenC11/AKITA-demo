import React, { useState, useEffect } from 'react';
import { User, SystemLog, UsageAnalytics, PrinterStatus } from '../types';
import { safeFetchJson } from '../lib/api';
import { Health, health } from '../lib/akita';
import { useLibrary } from '../lib/useLibrary';
import { PrinterTelemetryCard } from './PrinterTelemetryCard';
import { ManuscriptUploadSection } from './ManuscriptUploadSection';
import { LibraryNotice } from './LibraryNotice';
import { ChatView } from './ChatView';
import { Chat } from '../lib/useChat';
import {
  ShieldCheck,
  Upload,
  FileText,
  BarChart3,
  Terminal,
  Plus,
  Search,
  Cpu,
  Database,
  AlertCircle,
  RefreshCw,
  MessageSquare,
} from 'lucide-react';

interface AdminDashboardProps {
  user: User;
  printerStatus: PrinterStatus;
  chat: Chat;
  onLogout: () => void;
  onRefillPaper: () => Promise<void>;
  onToggleConnection: () => Promise<void>;
}

export const AdminDashboard: React.FC<AdminDashboardProps> = ({
  user,
  printerStatus,
  chat,
  onLogout,
  onRefillPaper,
  onToggleConnection,
}) => {
  const [activeAdminTab, setActiveAdminTab] = useState<'manuscripts' | 'chat' | 'upload' | 'analytics' | 'logs' | 'printer' | 'djangoAdmin'>('manuscripts');

  // Library State
  const library = useLibrary();
  const documents = library.documents ?? [];
  const [djangoSection, setDjangoSection] = useState<'pdfJournals' | 'socialAccounts'>('pdfJournals');
  const [searchAdminQuery, setSearchAdminQuery] = useState('');
  const filtered = documents.filter((d) => d.title.toLowerCase().includes(searchAdminQuery.trim().toLowerCase()));

  // Analytics & System Logs State
  const [systemLogs, setSystemLogs] = useState<SystemLog[]>([]);
  const [analytics, setAnalytics] = useState<UsageAnalytics | null>(null);
  const [engine, setEngine] = useState<Health | null>(null);
  const [engineError, setEngineError] = useState('');

  // Fetch Mock Logs and Analytics
  const loadAdminData = async () => {
    const [logsData, analyticsData] = await Promise.all([
      safeFetchJson('/api/admin/logs'),
      safeFetchJson('/api/admin/analytics'),
    ]);
    if (logsData && logsData.logs) setSystemLogs(logsData.logs);
    if (analyticsData && analyticsData.analytics) setAnalytics(analyticsData.analytics);
  };

  // Fetch AKITA document and vector counts
  const loadEngine = () => {
    setEngineError('');
    health().then(setEngine, (e: unknown) => setEngineError(e instanceof Error ? e.message : String(e)));
  };

  useEffect(() => {
    loadAdminData();
  }, []);

  useEffect(() => {
    if (activeAdminTab === 'analytics') loadEngine();
  }, [activeAdminTab]);

  const chatOpen = activeAdminTab === 'chat';
  return (
    <div className={`bg-slate-950 text-slate-100 flex flex-col md:flex-row ${activeAdminTab === 'chat' ? 'h-[calc(100dvh-65px)] overflow-hidden' : 'min-h-screen'}`}>
      
      {/* ADMIN SIDEBAR */}
      <aside className={`w-full md:w-64 bg-slate-900 border-r border-slate-800 p-4 shrink-0 flex flex-col justify-between ${chatOpen ? 'max-md:p-2' : ''}`}>
        <div className="space-y-6">
          
          <div className={`p-3.5 bg-indigo-950/60 border border-indigo-800/60 rounded-2xl flex items-center space-x-3 shadow-md ${chatOpen ? 'max-md:hidden' : ''}`}>
            <div className="p-2 bg-indigo-600 rounded-xl text-white font-black">
              <ShieldCheck className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-xs font-black text-white uppercase italic">R.A.I.J.I.N. Admin</h3>
              <p className="text-[10px] text-indigo-300 font-mono font-bold">admin_group2 • Faculty</p>
            </div>
          </div>

          <nav className={`space-y-1.5 text-xs font-extrabold uppercase tracking-wider ${chatOpen ? 'max-md:flex max-md:gap-1.5 max-md:space-y-0 max-md:overflow-x-auto max-md:[&>button]:w-auto max-md:[&>button]:shrink-0 max-md:[&>button]:whitespace-nowrap' : ''}`}>
            <button
              onClick={() => setActiveAdminTab('manuscripts')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeAdminTab === 'manuscripts'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <FileText className="w-4 h-4" />
              <span>Manage Manuscripts</span>
            </button>

            <button
              onClick={() => setActiveAdminTab('chat')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeAdminTab === 'chat'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <MessageSquare className="w-4 h-4" />
              <span>Chat</span>
            </button>

            <button
              onClick={() => setActiveAdminTab('upload')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeAdminTab === 'upload'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <Upload className="w-4 h-4" />
              <span>Upload Manuscript</span>
            </button>

            <button
              onClick={() => setActiveAdminTab('analytics')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeAdminTab === 'analytics'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <BarChart3 className="w-4 h-4" />
              <span>Usage Analytics</span>
            </button>

            <button
              onClick={() => setActiveAdminTab('logs')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeAdminTab === 'logs'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <Terminal className="w-4 h-4" />
              <span>System Logs</span>
            </button>

            <button
              onClick={() => setActiveAdminTab('printer')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeAdminTab === 'printer'
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/30 font-black'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              <Cpu className="w-4 h-4" />
              <span>Printer Maintenance</span>
            </button>

            {/* TAB FOR DJANGO ADMIN PANEL RECREATION (IMAGE 3) */}
            <button
              onClick={() => setActiveAdminTab('djangoAdmin')}
              className={`w-full px-3.5 py-3 rounded-xl flex items-center space-x-3 transition-all ${
                activeAdminTab === 'djangoAdmin'
                  ? 'bg-emerald-600 text-white shadow-lg shadow-emerald-600/30 font-black'
                  : 'text-emerald-400 bg-emerald-950/30 border border-emerald-800/30 hover:bg-emerald-900/50'
              }`}
            >
              <Database className="w-4 h-4" />
              <span>Django Administration</span>
            </button>
          </nav>

        </div>

        <button
          onClick={onLogout}
          className={`w-full py-3 bg-slate-950 hover:bg-red-500/10 hover:text-red-400 border border-slate-800 text-slate-400 text-xs font-bold uppercase tracking-wider rounded-xl transition-all ${chatOpen ? 'max-md:hidden' : ''}`}
        >
          Exit Admin Dashboard
        </button>
      </aside>

      {/* MAIN ADMIN AREA */}
      <main className={activeAdminTab === 'chat' ? 'flex-1 min-w-0 min-h-0 flex flex-col' : 'flex-1 p-4 sm:p-6 lg:p-8 overflow-y-auto'}>

        {activeAdminTab === 'chat' ? (
          <ChatView {...chat} />
        ) : /* SECTION 1: MANAGE MANUSCRIPTS */ activeAdminTab === 'manuscripts' ? (
          <div className="space-y-6 max-w-6xl mx-auto">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <h2 className="text-xl font-black text-white uppercase italic">Manuscript Records Management</h2>
                <p className="text-xs text-slate-400 font-medium">Every PDF in the AKITA library, newest first.</p>
              </div>

              <button
                onClick={() => setActiveAdminTab('upload')}
                className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-black uppercase tracking-wider rounded-xl flex items-center space-x-2 shadow-lg shadow-indigo-600/30"
              >
                <Plus className="w-4 h-4" />
                <span>Upload New PDF Manuscript</span>
              </button>
            </div>

            {/* Filter Input */}
            <div className="relative max-w-md">
              <Search className="w-4 h-4 absolute left-3.5 top-3.5 text-slate-500" />
              <input
                type="search"
                value={searchAdminQuery}
                onChange={(e) => setSearchAdminQuery(e.target.value)}
                aria-label="Filter manuscripts by title"
                placeholder="Filter manuscripts by title..."
                className="w-full pl-10 pr-4 py-3 bg-slate-900 border border-slate-800 rounded-xl text-xs font-bold text-slate-200 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>

            {/* Table */}
            {documents.length === 0 ? (
              <LibraryNotice library={library} emptyHint="Upload a PDF in the Upload tab." />
            ) : (
              <div className="bg-slate-900 border border-slate-800 rounded-2xl overflow-hidden shadow-xl">
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs text-slate-300">
                    <thead className="bg-slate-950 text-slate-400 border-b border-slate-800 uppercase text-[10px] tracking-wider font-bold">
                      <tr>
                        <th className="p-4">Title</th>
                        <th className="p-4">Filename</th>
                        <th className="p-4 text-right">Pages</th>
                        <th className="p-4 text-right">Passages</th>
                        <th className="p-4">Added</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/80">
                      {filtered.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="p-8 text-center text-slate-400 font-bold">
                            No title matches "{searchAdminQuery.trim()}".
                          </td>
                        </tr>
                      ) : (
                        filtered.map((doc) => (
                          <tr key={doc.id} className="hover:bg-slate-800/40 transition-colors">
                            <td className="p-4 max-w-md">
                              <div className="font-bold text-white">{doc.title}</div>
                              <div className="text-[10px] text-slate-500 font-mono truncate">{doc.id}</div>
                            </td>
                            <td className="p-4 text-slate-300 font-mono text-[11px] max-w-[14rem] truncate">{doc.filename}</td>
                            <td className="p-4 text-slate-300 font-mono text-[11px] font-bold text-right">{doc.pages}</td>
                            <td className="p-4 text-slate-300 font-mono text-[11px] font-bold text-right">{doc.chunks}</td>
                            <td className="p-4 text-slate-400 font-mono text-[11px] whitespace-nowrap">
                              {new Date(doc.added_at).toLocaleDateString()}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

          </div>
        ) : activeAdminTab === 'upload' ? (
          
          /* SECTION 2: UPLOAD MANUSCRIPT TAB (AKITA ingest) */
          <ManuscriptUploadSection onUploadSuccess={library.reload} />
        ) : activeAdminTab === 'analytics' ? (
          
          /* SECTION 3: USAGE ANALYTICS */
          <div className="space-y-6 max-w-5xl mx-auto">
            <div>
              <h2 className="text-xl font-black text-white uppercase italic flex items-center gap-2">
                <BarChart3 className="w-5 h-5 text-indigo-400" /> Kiosk & HPC System Analytics
              </h2>
              <p className="text-xs text-slate-400 mt-1 font-medium">Real-time telemetry on literature queries, print frequencies, and HPC cluster latency.</p>
            </div>

            {engineError && (
              <div role="alert" className="p-4 bg-red-500/10 border border-red-500/30 rounded-2xl text-red-400 text-xs font-bold flex flex-wrap items-center gap-3">
                <AlertCircle className="w-5 h-5 shrink-0" />
                <span className="flex-1">{engineError}</span>
                <button
                  type="button"
                  onClick={loadEngine}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 text-white text-[11px] font-black uppercase tracking-wider rounded-xl inline-flex items-center gap-1.5"
                >
                  <RefreshCw className="w-3.5 h-3.5" /> Try again
                </button>
              </div>
            )}

            {analytics && (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <div className="p-5 bg-slate-900 border border-slate-800 rounded-2xl shadow-md">
                  <div className="text-xs font-bold uppercase tracking-wider text-slate-400">Total Indexed Manuscripts</div>
                  <div className="text-2xl font-black text-white mt-1 italic">{engine ? engine.documents : '–'}</div>
                  <div className="text-[10px] font-mono text-indigo-400 mt-1">PDFs in the AKITA library</div>
                </div>

                <div className="p-5 bg-slate-900 border border-slate-800 rounded-2xl shadow-md">
                  <div className="text-xs font-bold uppercase tracking-wider text-slate-400">Searches Today</div>
                  <div className="text-2xl font-black text-white mt-1 italic">{analytics.totalSearchesToday}</div>
                  <div className="text-[10px] font-mono text-emerald-400 mt-1">Avg Latency: {analytics.avgHpcLatencyMs} ms</div>
                </div>

                <div className="p-5 bg-slate-900 border border-slate-800 rounded-2xl shadow-md">
                  <div className="text-xs font-bold uppercase tracking-wider text-slate-400">Printed Documents</div>
                  <div className="text-2xl font-black text-white mt-1 italic">{analytics.totalPrintsToday}</div>
                  <div className="text-[10px] font-mono text-purple-400 mt-1">Kiosk Station #1</div>
                </div>

                <div className="p-5 bg-slate-900 border border-slate-800 rounded-2xl shadow-md">
                  <div className="text-xs font-bold uppercase tracking-wider text-slate-400">HPC GPU Grid Nodes</div>
                  <div className="text-2xl font-black text-white mt-1 italic">
                    {analytics.hpcNodeStatus.activeNodes}/{analytics.hpcNodeStatus.totalNodes}
                  </div>
                  <div className="text-[10px] font-mono text-indigo-400 mt-1">Vector index: {engine ? engine.chunks : '–'} vectors</div>
                </div>
              </div>
            )}

          </div>
        ) : activeAdminTab === 'logs' ? (
          
          /* SECTION 4: SYSTEM LOGS */
          <div className="space-y-6 max-w-5xl mx-auto">
            <h2 className="text-xl font-black text-white uppercase italic flex items-center gap-2">
              <Terminal className="w-5 h-5 text-indigo-400" /> Kiosk & HPC Cluster Audit Logs
            </h2>

            <div className="bg-slate-900 border border-slate-800 rounded-3xl p-4 font-mono text-xs space-y-2 max-h-[600px] overflow-y-auto shadow-2xl">
              {systemLogs.map((log) => (
                <div key={log.id} className="p-3 bg-slate-950 rounded-xl border border-slate-800 space-y-1">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-slate-500">{log.timestamp}</span>
                    <span
                      className={`px-2.5 py-0.5 rounded text-[10px] font-black uppercase tracking-wider ${
                        log.level === 'HPC_EVENT'
                          ? 'bg-purple-500/20 text-purple-300 border border-purple-500/30'
                          : log.level === 'WARN'
                          ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                          : 'bg-indigo-500/20 text-indigo-300 border border-indigo-500/30'
                      }`}
                    >
                      {log.level}
                    </span>
                  </div>
                  <div className="text-slate-200 font-bold">[{log.source}] {log.message}</div>
                  {log.details && <div className="text-[11px] text-slate-400">{log.details}</div>}
                </div>
              ))}
            </div>
          </div>
        ) : activeAdminTab === 'printer' ? (
          
          /* SECTION 5: PRINTER MAINTENANCE */
          <div className="max-w-5xl mx-auto">
            <PrinterTelemetryCard
              status={printerStatus}
              onRefillPaper={onRefillPaper}
              onToggleConnection={onToggleConnection}
            />
          </div>
        ) : (
          
          /* SECTION 6: AUTHENTIC RECREATION OF DJANGO ADMINISTRATION (IMAGE 3) */
          <div className="bg-slate-100 text-slate-800 min-h-[700px] rounded-xl overflow-hidden shadow-2xl font-sans border border-slate-300">
            
            {/* Django Admin Header */}
            <div className="bg-[#417690] text-white p-3 px-6 flex items-center justify-between">
              <h1 className="text-lg font-normal tracking-wide">Django administration</h1>
              <div className="text-xs text-slate-200">
                WELCOME, <strong className="text-white">ADMIN_GROUP2</strong>. / <span className="underline cursor-pointer">VIEW SITE</span> / <span className="underline cursor-pointer">CHANGE PASSWORD</span>
              </div>
            </div>

            {/* Breadcrumb Bar (Photo 3) */}
            <div className="bg-[#264b5d] text-slate-200 text-xs p-2 px-6 border-b border-slate-400 flex items-center space-x-1">
              <span>Home</span>
              <span>›</span>
              <span>{djangoSection === 'pdfJournals' ? 'Research App' : 'Social Accounts'}</span>
              <span>›</span>
              <span className="text-white font-semibold">
                {djangoSection === 'pdfJournals' ? 'Pdf journals' : 'Social accounts'}
              </span>
            </div>

            {/* Django Admin Split Body */}
            <div className="flex flex-col md:flex-row">
              
              {/* Django Admin Left Sidebar (Image 3) */}
              <div className="w-full md:w-64 bg-[#f8f9fa] border-r border-slate-300 p-3 space-y-4 text-xs">
                
                {/* Search Filter Box */}
                <input
                  type="text"
                  placeholder="Start typing to filter..."
                  className="w-full p-1.5 border border-slate-300 rounded text-xs bg-white"
                />

                {/* Group 1: ACCOUNTS */}
                <div className="space-y-1">
                  <div className="bg-[#79aec8] text-white font-bold p-1.5 uppercase text-[10px] tracking-wider">
                    ACCOUNTS
                  </div>
                  <div className="flex items-center justify-between p-1 pl-2 hover:bg-slate-200 cursor-pointer text-slate-700">
                    <span className="text-[#447e9b]">Email addresses</span>
                    <span className="text-[10px] text-[#447e9b] hover:underline">+ Add</span>
                  </div>
                </div>

                {/* Group 2: AUTHENTICATION AND AUTHORIZATION */}
                <div className="space-y-1">
                  <div className="bg-[#79aec8] text-white font-bold p-1.5 uppercase text-[10px] tracking-wider">
                    AUTHENTICATION AND AUTHORIZATION
                  </div>
                  <div className="flex items-center justify-between p-1 pl-2 hover:bg-slate-200 cursor-pointer text-slate-700">
                    <span className="text-[#447e9b]">Groups</span>
                    <span className="text-[10px] text-[#447e9b] hover:underline">+ Add</span>
                  </div>
                </div>

                {/* Group 3: MYAPP / RESEARCH_APP */}
                <div className="space-y-1">
                  <div className="bg-[#79aec8] text-white font-bold p-1.5 uppercase text-[10px] tracking-wider">
                    MYAPP / RESEARCH_APP
                  </div>
                  <div 
                    onClick={() => setDjangoSection('pdfJournals')}
                    className={`flex items-center justify-between p-1 pl-2 cursor-pointer ${
                      djangoSection === 'pdfJournals' ? 'bg-[#ffffcc] text-slate-900 font-bold' : 'hover:bg-slate-200 text-slate-700'
                    }`}
                  >
                    <span className="text-[#447e9b]">Pdf journals</span>
                    <span 
                      onClick={(e) => { e.stopPropagation(); setActiveAdminTab('upload'); }}
                      className="text-[10px] text-[#447e9b] hover:underline"
                    >
                      + Add
                    </span>
                  </div>
                </div>

                {/* Group 4: SITES */}
                <div className="space-y-1">
                  <div className="bg-[#79aec8] text-white font-bold p-1.5 uppercase text-[10px] tracking-wider">
                    SITES
                  </div>
                  <div className="flex items-center justify-between p-1 pl-2 hover:bg-slate-200 cursor-pointer text-slate-700">
                    <span className="text-[#447e9b]">Sites</span>
                    <span className="text-[10px] text-[#447e9b] hover:underline">+ Add</span>
                  </div>
                </div>

                {/* Group 5: SOCIAL ACCOUNTS (Highlighted) */}
                <div className="space-y-1">
                  <div className="bg-[#79aec8] text-white font-bold p-1.5 uppercase text-[10px] tracking-wider">
                    SOCIAL ACCOUNTS
                  </div>
                  <div 
                    onClick={() => setDjangoSection('socialAccounts')}
                    className={`flex items-center justify-between p-1 pl-2 cursor-pointer ${
                      djangoSection === 'socialAccounts' ? 'bg-[#ffffcc] text-slate-900 font-bold' : 'hover:bg-slate-200 text-slate-700'
                    }`}
                  >
                    <span className="text-slate-900">Social accounts</span>
                    <span className="text-[10px] text-[#447e9b] hover:underline">+ Add</span>
                  </div>
                  <div className="flex items-center justify-between p-1 pl-2 hover:bg-slate-200 cursor-pointer text-slate-700">
                    <span className="text-[#447e9b]">Social application tokens</span>
                    <span className="text-[10px] text-[#447e9b] hover:underline">+ Add</span>
                  </div>
                  <div className="flex items-center justify-between p-1 pl-2 hover:bg-slate-200 cursor-pointer text-slate-700">
                    <span className="text-[#447e9b]">Social applications</span>
                    <span className="text-[10px] text-[#447e9b] hover:underline">+ Add</span>
                  </div>
                </div>

              </div>

              {/* Django Admin Main Content Table */}
              {djangoSection === 'pdfJournals' ? (
                <div className="flex-1 p-6 space-y-4">
                  <div className="flex justify-between items-center">
                    <h2 className="text-lg font-normal text-slate-700">Pdf journals</h2>
                    <button
                      onClick={() => setActiveAdminTab('upload')}
                      className="px-3 py-1 bg-[#417690] hover:bg-[#2c5366] text-white text-xs font-semibold rounded shadow-sm"
                    >
                      + Add pdf journal
                    </button>
                  </div>

                  {library.error ? (
                    <div role="alert" className="p-12 text-center bg-white border border-slate-300 rounded space-y-3">
                      <p className="text-[#ba2121] text-sm font-medium">{library.error}</p>
                      <button
                        onClick={library.reload}
                        className="px-4 py-2 bg-[#417690] hover:bg-[#2c5366] text-white text-xs font-bold rounded"
                      >
                        Try again
                      </button>
                    </div>
                  ) : !library.documents ? (
                    <div className="p-12 text-center bg-white border border-slate-300 rounded text-slate-600 text-sm" role="status">
                      Loading the library...
                    </div>
                  ) : documents.length === 0 ? (
                    <div className="p-12 text-center bg-white border border-slate-300 rounded space-y-3">
                      <p className="text-slate-600 text-sm font-medium">The library is empty. Upload a PDF in the Upload tab.</p>
                      <button
                        onClick={() => setActiveAdminTab('upload')}
                        className="px-4 py-2 bg-[#417690] hover:bg-[#2c5366] text-white text-xs font-bold rounded"
                      >
                        + Add and Upload PDF Manuscript
                      </button>
                    </div>
                  ) : (
                    <div className="overflow-x-auto border border-slate-300">
                      <table className="w-full border-collapse text-xs text-left">
                        <thead className="bg-[#79aec8] text-white">
                          <tr>
                            <th className="p-2 border-r border-slate-300">MANUSCRIPT TITLE</th>
                            <th className="p-2 border-r border-slate-300">FILENAME</th>
                            <th className="p-2 border-r border-slate-300 text-right">PAGES</th>
                            <th className="p-2 border-r border-slate-300 text-right">PASSAGES</th>
                            <th className="p-2">ADDED</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-200">
                          {documents.map((doc, idx) => (
                            <tr key={doc.id} className={idx % 2 === 0 ? 'bg-white' : 'bg-[#f8f9fa]'}>
                              <td className="p-2 border-r border-slate-300 font-medium">
                                <span className="text-[#447e9b] font-bold block">{doc.title}</span>
                                <span className="text-[10px] text-slate-400 font-mono">{doc.id}</span>
                              </td>
                              <td className="p-2 border-r border-slate-300 font-mono text-[11px] whitespace-nowrap">{doc.filename}</td>
                              <td className="p-2 border-r border-slate-300 font-mono text-[11px] text-right">{doc.pages}</td>
                              <td className="p-2 border-r border-slate-300 font-mono text-[11px] text-right">{doc.chunks}</td>
                              <td className="p-2 font-mono text-[11px] whitespace-nowrap">{new Date(doc.added_at).toLocaleDateString()}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {library.documents && (
                    <div className="text-xs text-slate-500 pt-2">
                      {library.documents.length} pdf journals
                    </div>
                  )}
                </div>
              ) : (
                <div className="flex-1 p-6 space-y-4">
                  <div className="flex justify-between items-center">
                    <h2 className="text-lg font-normal text-slate-700">Select social account to change</h2>
                    <button className="px-3 py-1 bg-[#417690] text-white text-xs font-semibold rounded">
                      + Add social account
                    </button>
                  </div>

                  {/* Action Bar */}
                  <div className="p-2 bg-[#f8f9fa] border border-slate-300 text-xs flex items-center space-x-2">
                    <span className="text-slate-600 font-semibold">Action:</span>
                    <select className="border border-slate-300 p-1 text-xs bg-white rounded">
                      <option>---------</option>
                      <option>Delete selected social accounts</option>
                    </select>
                    <button className="px-2 py-1 bg-white border border-slate-300 text-slate-700 text-xs">
                      Go
                    </button>
                    <span className="text-slate-500 text-[11px] ml-auto">3 selected</span>
                  </div>

                  {/* Record List Table */}
                  <table className="w-full border-collapse border border-slate-300 text-xs text-left">
                    <thead className="bg-[#79aec8] text-white">
                      <tr>
                        <th className="p-2 border border-slate-300 w-8">
                          <input type="checkbox" />
                        </th>
                        <th className="p-2 border border-slate-300">USER</th>
                        <th className="p-2 border border-slate-300">PROVIDER</th>
                        <th className="p-2 border border-slate-300">UID</th>
                        <th className="p-2 border border-slate-300">LAST LOGIN</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200">
                      <tr className="bg-white">
                        <td className="p-2"><input type="checkbox" /></td>
                        <td className="p-2 text-[#447e9b] font-medium">1234 (Peter Parker)</td>
                        <td className="p-2">Student Auth Portal</td>
                        <td className="p-2 font-mono">std-1234-uuid</td>
                        <td className="p-2 text-slate-500">Aug. 9, 2026, 04:30 a.m.</td>
                      </tr>
                      <tr className="bg-[#f8f9fa]">
                        <td className="p-2"><input type="checkbox" /></td>
                        <td className="p-2 text-[#447e9b] font-medium">2024101 (Maria Dela Cruz)</td>
                        <td className="p-2">Student Auth Portal</td>
                        <td className="p-2 font-mono">std-2024101-uuid</td>
                        <td className="p-2 text-slate-500">Aug. 8, 2026, 02:15 p.m.</td>
                      </tr>
                      <tr className="bg-white">
                        <td className="p-2"><input type="checkbox" /></td>
                        <td className="p-2 text-[#447e9b] font-medium">admin_group2 (Faculty Admin)</td>
                        <td className="p-2">Faculty Group 2</td>
                        <td className="p-2 font-mono">adm-group2-uuid</td>
                        <td className="p-2 text-slate-500">Aug. 9, 2026, 04:37 a.m.</td>
                      </tr>
                    </tbody>
                  </table>

                  <div className="text-xs text-slate-500 pt-2">
                    3 social accounts
                  </div>
                </div>
              )}

            </div>
          </div>
        )}

      </main>
    </div>
  );
};
