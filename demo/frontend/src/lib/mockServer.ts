// Fake on purpose: kiosk routes live in browser memory.
import { PrintJob, SystemLog, User } from '../types';
import {
  INITIAL_PRINTER_STATUS,
  INITIAL_SYSTEM_LOGS,
  INITIAL_USAGE_ANALYTICS,
  SEED_USERS,
} from '../data/mockDatabase';

type MockResponse = { status: number; body: unknown };
type Body = Record<string, any>;
type Handler = (params: string[], body: Body) => MockResponse;

const PREFIXES = ['/api/auth/', '/api/printer/', '/api/user/', '/api/admin/'];

const users = structuredClone(SEED_USERS);
const printerStatus = structuredClone(INITIAL_PRINTER_STATUS);
const systemLogs: SystemLog[] = structuredClone(INITIAL_SYSTEM_LOGS);
const usageAnalytics = structuredClone(INITIAL_USAGE_ANALYTICS);
const userBookmarks: Record<string, string[]> = {};
const userPrints: Record<string, PrintJob[]> = {};

// Adds one entry to the admin audit log.
function addLog(level: SystemLog['level'], source: string, message: string, details?: string) {
  systemLogs.unshift({
    id: `log-${Date.now()}-${Math.floor(Math.random() * 1000)}`,
    timestamp: new Date().toLocaleTimeString(),
    level,
    source,
    message,
    details,
  });
  if (systemLogs.length > 100) systemLogs.pop();
}

// Copies a user without the password field.
function publicUser(u: User & { passwordHash: string }): User {
  const { passwordHash: _, ...rest } = u;
  return rest;
}

// Checks seed credentials, as RAIJIN server.ts did.
function login(_: string[], body: Body): MockResponse {
  const { username, password, isAdmin } = body;
  if (!username || !password) {
    return { status: 400, body: { error: 'Username and password are required.' } };
  }
  const cleanUsername = String(username).trim();
  const cleanPassword = String(password).trim();

  if (isAdmin) {
    const adminUser = users.find((u) => u.role === 'admin' && u.username === 'admin_group2');
    if (cleanUsername === 'admin_group2' && cleanPassword === '7654' && adminUser) {
      addLog('INFO', 'JWT Authentication', `Admin login granted for ${adminUser.username}`, 'Role: admin');
      return { status: 200, body: { token: `jwt-admin-${Date.now()}`, user: publicUser(adminUser) } };
    }
    addLog('WARN', 'JWT Authentication', `Admin login failed for ${cleanUsername}`, 'Invalid credentials');
    return { status: 401, body: { error: 'Invalid admin username or code. Expected admin_group2 / 7654.' } };
  }

  const found = users.find(
    (u) =>
      u.role === 'student' &&
      (u.username.toLowerCase() === cleanUsername.toLowerCase() ||
        u.studentNumber?.toLowerCase() === cleanUsername.toLowerCase())
  );
  if (found && found.passwordHash.toUpperCase() === cleanPassword.toUpperCase()) {
    addLog('INFO', 'JWT Authentication', `Student login granted for Student #${found.studentNumber}`, `User: ${found.fullName}`);
    return { status: 200, body: { token: `jwt-student-${found.id}-${Date.now()}`, user: publicUser(found) } };
  }

  if (!found && /^\d+$/.test(cleanUsername) && cleanPassword === cleanPassword.toUpperCase() && cleanPassword.length >= 2) {
    const newStudent = {
      id: `user-${cleanUsername}`,
      username: cleanUsername,
      studentNumber: cleanUsername,
      surname: cleanPassword,
      passwordHash: cleanPassword,
      fullName: `Student ${cleanUsername}`,
      email: `student.${cleanUsername}@univ.edu`,
      role: 'student' as const,
      department: 'Engineering Department',
      bio: 'Registered Kiosk Student Researcher.',
      profileImage: '/spideyman.jpg',
    };
    users.push(newStudent);
    addLog('INFO', 'JWT Authentication', `New student registered and signed in: #${cleanUsername}`);
    return { status: 200, body: { token: `jwt-student-${newStudent.id}-${Date.now()}`, user: publicUser(newStudent) } };
  }

  addLog('WARN', 'JWT Authentication', `Student login failed for ID #${cleanUsername}`, 'Surname check failed');
  return {
    status: 401,
    body: { error: 'Invalid Student Number or Surname. Password must be your Surname in ALL CAPS (e.g., 1234 / PARKER).' },
  };
}

// Updates the editable profile fields.
function updateProfile(_: string[], body: Body): MockResponse {
  const user = users.find((u) => u.id === body.userId);
  if (!user) return { status: 404, body: { error: 'User not found' } };
  if (body.username) user.username = body.username;
  if (body.fullName) user.fullName = body.fullName;
  if (body.email) user.email = body.email;
  if (body.bio !== undefined) user.bio = body.bio;
  if (body.profileImage) user.profileImage = body.profileImage;
  addLog('INFO', 'User Profile', `Updated profile settings for ${user.fullName}`, `ID: ${user.id}`);
  return { status: 200, body: { user: publicUser(user) } };
}

// Adds a bookmark document id once.
function addBookmark([userId]: string[], body: Body): MockResponse {
  const list = (userBookmarks[userId] ??= []);
  if (body.manuscriptId && !list.includes(body.manuscriptId)) list.push(body.manuscriptId);
  return { status: 200, body: { bookmarks: list } };
}

// Removes one bookmark document id.
function removeBookmark([userId, docId]: string[]): MockResponse {
  userBookmarks[userId] = (userBookmarks[userId] ?? []).filter((id) => id !== docId);
  return { status: 200, body: { bookmarks: userBookmarks[userId] } };
}

// Prints from the body; the mock holds no list.
function print([userId]: string[], body: Body): MockResponse {
  const { manuscriptId, manuscriptTitle, pages, bookmarkAlso } = body;
  if (!manuscriptId || !manuscriptTitle || !(Number(pages) > 0)) {
    return { status: 400, body: { error: 'Print request needs a document id, title, and page count.' } };
  }
  if (!printerStatus.isConnected) {
    return { status: 400, body: { error: 'Printer Error: Printer is currently disconnected from network.' } };
  }
  if (printerStatus.paperTray.sheetCount < pages) {
    return { status: 400, body: { error: 'Printer Error: Insufficient paper in paper tray. Please request faculty refill.' } };
  }

  printerStatus.paperTray.sheetCount -= pages;
  const ink = printerStatus.inkLevels;
  ink.black = Math.max(5, Number((ink.black - 0.4).toFixed(1)));
  ink.cyan = Math.max(5, Number((ink.cyan - 0.2).toFixed(1)));
  ink.magenta = Math.max(5, Number((ink.magenta - 0.2).toFixed(1)));
  ink.yellow = Math.max(5, Number((ink.yellow - 0.2).toFixed(1)));
  printerStatus.sensorTelemetry.opticalStackHeightMm = Number((printerStatus.paperTray.sheetCount * 0.1).toFixed(1));

  const user = users.find((u) => u.id === userId);
  const job: PrintJob = {
    id: `job-${Date.now()}`,
    manuscriptId,
    manuscriptTitle,
    studentId: userId,
    studentName: user ? user.fullName : `Student ${userId}`,
    timestamp: new Date().toISOString(),
    pages,
    status: 'Completed',
    inkUsedPercent: 0.8,
  };
  (userPrints[userId] ??= []).unshift(job);
  usageAnalytics.totalPrintsToday += 1;
  if (bookmarkAlso) addBookmark([userId], { manuscriptId });

  addLog('INFO', 'Printer Kiosk Daemon', `Print job #${job.id} executed for "${manuscriptTitle}" (${pages} pages)`, `Student: ${job.studentName}`);
  return {
    status: 200,
    body: { success: true, job, printerStatus, message: `Print command sent to ${printerStatus.model}! ${pages} pages printed.` },
  };
}

// Refills paper, and ink when asked.
function refill(_: string[], body: Body): MockResponse {
  const sheets = Number(body.sheets ?? 250);
  const tray = printerStatus.paperTray;
  tray.sheetCount = Math.min(500, tray.sheetCount + sheets);
  tray.hasPaperJam = false;
  tray.isTrayOpen = false;
  printerStatus.sensorTelemetry.opticalStackHeightMm = Number((tray.sheetCount * 0.1).toFixed(1));
  if (body.fillInk) printerStatus.inkLevels = { black: 100, cyan: 100, magenta: 100, yellow: 100 };
  addLog('INFO', 'Hardware Maintenance', `Refilled paper tray (+${sheets} sheets). Optical height: ${printerStatus.sensorTelemetry.opticalStackHeightMm}mm`);
  return { status: 200, body: { printerStatus } };
}

// Flips the printer network state.
function toggleConnection(): MockResponse {
  printerStatus.isConnected = !printerStatus.isConnected;
  addLog(
    printerStatus.isConnected ? 'INFO' : 'WARN',
    'Printer Hardware Daemon',
    `Printer connectivity toggled: ${printerStatus.isConnected ? 'CONNECTED / ONLINE' : 'DISCONNECTED / OFFLINE'}`
  );
  return { status: 200, body: { printerStatus } };
}

const ROUTES: [string, RegExp, Handler][] = [
  ['POST', /^\/api\/auth\/login$/, login],
  ['PUT', /^\/api\/auth\/profile$/, updateProfile],
  ['GET', /^\/api\/user\/([^/]+)\/bookmarks$/, ([u]) => ({ status: 200, body: { bookmarks: userBookmarks[u] ?? [] } })],
  ['POST', /^\/api\/user\/([^/]+)\/bookmarks$/, addBookmark],
  ['DELETE', /^\/api\/user\/([^/]+)\/bookmarks\/([^/]+)$/, removeBookmark],
  ['GET', /^\/api\/user\/([^/]+)\/prints$/, ([u]) => ({ status: 200, body: { prints: userPrints[u] ?? [] } })],
  ['POST', /^\/api\/user\/([^/]+)\/print$/, print],
  ['GET', /^\/api\/printer\/status$/, () => {
    printerStatus.sensorTelemetry.lastPolledTime = new Date().toLocaleTimeString();
    return { status: 200, body: { printerStatus } };
  }],
  ['POST', /^\/api\/printer\/refill$/, refill],
  ['POST', /^\/api\/printer\/toggle-connection$/, toggleConnection],
  ['GET', /^\/api\/admin\/logs$/, () => ({ status: 200, body: { logs: systemLogs } })],
  ['GET', /^\/api\/admin\/analytics$/, () => ({ status: 200, body: { analytics: usageAnalytics } })],
];

// Answers a kiosk path, or null for any other path.
export function mockRequest(method: string, path: string, body?: unknown): MockResponse | null {
  const pathname = path.split('?')[0];
  if (!PREFIXES.some((p) => pathname.startsWith(p))) return null;
  for (const [m, pattern, handler] of ROUTES) {
    const match = pattern.exec(pathname);
    if (match && m === method.toUpperCase()) {
      const params = match.slice(1).map(decodeURIComponent);
      const res = handler(params, (body ?? {}) as Body);
      return { status: res.status, body: structuredClone(res.body) };
    }
  }
  return { status: 404, body: { error: `API endpoint not found: ${method} ${pathname}` } };
}
