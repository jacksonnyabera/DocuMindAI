"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type DragEvent as ReactDragEvent,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from "react";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { EmptyState } from "@/components/ui/EmptyState";
import { Skeleton } from "@/components/ui/Skeleton";

/* -------------------------------------------------------------------- */
/* Types                                                                 */
/* -------------------------------------------------------------------- */

type Profile = {
  full_name: string;
  email: string;
};

type Source = {
  document_id: string;
  filename: string;
  page_number: number;
  similarity_score?: number;
};

type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: Source[];
  isError?: boolean;
};

type DocumentItem = {
  id: string;
  filename: string;
  file_type?: string;
  status: string;
  total_pages: number;
  total_chunks: number;
  created_at: string;
  job_status?: string | null;
};

type WorkspaceProps = {
  profile: Profile;
  onLogout: () => void;
  initials: string;
};

type View = "chat" | "documents";

/* -------------------------------------------------------------------- */
/* Static data                                                           */
/* -------------------------------------------------------------------- */

const SUGGESTIONS = [
  {
    icon: "search",
    title: "Understand a document",
    prompt: "Summarize the key points in my uploaded documents.",
    description: "A clear summary of any record",
  },
  {
    icon: "file",
    title: "Find financial information",
    prompt: "Find important financial figures in my documents.",
    description: "Figures, amounts and totals",
  },
  {
    icon: "clock",
    title: "Prepare for deadlines",
    prompt: "What tax deadlines should our firm prepare for?",
    description: "Dates, obligations and filings",
  },
  {
    icon: "check",
    title: "Review records",
    prompt: "What information appears to be missing from these records?",
    description: "Gaps in the current records",
  },
] as const;

const ACCEPTED_FILE_TYPES = ".pdf,application/pdf";

/* -------------------------------------------------------------------- */
/* Utilities                                                             */
/* -------------------------------------------------------------------- */

function getErrorMessage(data: unknown, fallback: string): string {
  if (data && typeof data === "object" && "detail" in data) {
    const detail = (data as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String((item as { msg: unknown }).msg)
            : "Please check the information and try again.",
        )
        .join(" ");
    }
  }
  if (data && typeof data === "object" && "message" in data) {
    const message = (data as { message?: unknown }).message;
    if (typeof message === "string") return message;
  }
  return fallback;
}

type DocumentLabel = "Ready" | "Preparing" | "Getting ready" | "Needs attention";

function documentLabel(status: string): DocumentLabel {
  switch (status.toLowerCase()) {
    case "completed":
    case "ready":
      return "Ready";
    case "processing":
      return "Preparing";
    case "pending":
    case "queued":
      return "Getting ready";
    case "failed":
      return "Needs attention";
    default:
      return "Getting ready";
  }
}

function documentBadgeTone(label: DocumentLabel): BadgeTone {
  switch (label) {
    case "Ready":
      return "success";
    case "Preparing":
      return "warning";
    case "Needs attention":
      return "danger";
    default:
      return "neutral";
  }
}

function formatDate(value: string): string {
  if (!value) return "Recently added";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Recently added";
  return new Intl.DateTimeFormat("en", {
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(date);
}

function isPdf(file: File): boolean {
  return (
    file.type === "application/pdf" ||
    file.name.toLowerCase().endsWith(".pdf")
  );
}

/* -------------------------------------------------------------------- */
/* Icons                                                                 */
/* -------------------------------------------------------------------- */

type IconName =
  | "plus"
  | "search"
  | "message"
  | "folder"
  | "paperclip"
  | "arrow"
  | "chevron"
  | "menu"
  | "close"
  | "logout"
  | "file"
  | "refresh"
  | "check"
  | "clock"
  | "spark"
  | "copy";

const ICON_PATHS: Record<IconName, ReactNode> = {
  plus: <path d="M12 5v14M5 12h14" />,
  search: (
    <>
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-4-4" />
    </>
  ),
  message: (
    <path d="M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8A8.5 8.5 0 0 1 8.7 3.9a8.4 8.4 0 0 1 3.8-.9h.5a8.5 8.5 0 0 1 8 8z" />
  ),
  folder: (
    <path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
  ),
  paperclip: (
    <path d="m21.4 11.6-8.9 8.9a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5" />
  ),
  arrow: (
    <>
      <path d="M12 19V5" />
      <path d="m5 12 7-7 7 7" />
    </>
  ),
  chevron: <path d="m9 18 6-6-6-6" />,
  menu: (
    <>
      <path d="M4 6h16M4 12h16M4 18h16" />
    </>
  ),
  close: (
    <>
      <path d="m18 6-12 12M6 6l12 12" />
    </>
  ),
  logout: (
    <>
      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
      <path d="m16 17 5-5-5-5M21 12H9" />
    </>
  ),
  file: (
    <>
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <path d="M14 2v6h6M8 13h8M8 17h8" />
    </>
  ),
  refresh: (
    <>
      <path d="M20 7v5h-5M4 17v-5h5" />
      <path d="M5.6 9a7 7 0 0 1 11.6-2L20 12M4 12l2.8 5a7 7 0 0 0 11.6-2" />
    </>
  ),
  check: <path d="m5 12 4 4L19 6" />,
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  spark: (
    <path d="m12 3 1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z" />
  ),
  copy: (
    <>
      <rect x="9" y="9" width="11" height="11" rx="2" />
      <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
    </>
  ),
};

function Icon({ name, size = 19 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {ICON_PATHS[name]}
    </svg>
  );
}

/* -------------------------------------------------------------------- */
/* Workspace                                                             */
/* -------------------------------------------------------------------- */

export default function Workspace({
  profile,
  onLogout,
  initials,
}: WorkspaceProps) {
  const [view, setView] = useState<View>("chat");
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");

  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [documentsLoading, setDocumentsLoading] = useState(false);
  const [documentsError, setDocumentsError] = useState("");

  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [dragActive, setDragActive] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  const firstName = profile.full_name?.trim().split(/\s+/)[0] || "there";
  const hasMessages = messages.length > 0;

  /* ---------------------------------------------------------------- */
  /* Data                                                             */
  /* ---------------------------------------------------------------- */

  const loadDocuments = useCallback(async () => {
    setDocumentsLoading(true);
    setDocumentsError("");

    try {
      const response = await fetch("/api/documents?limit=100&offset=0", {
        cache: "no-store",
      });
      const data: unknown = await response.json().catch(() => null);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(data, "We couldn't load your documents."),
        );
      }

      const items = Array.isArray(data)
        ? data
        : data &&
            typeof data === "object" &&
            Array.isArray((data as { documents?: unknown }).documents)
          ? (data as { documents: unknown[] }).documents
          : [];

      setDocuments(items as DocumentItem[]);
    } catch (error) {
      setDocumentsError(
        error instanceof Error
          ? error.message
          : "We couldn't load your documents.",
      );
    } finally {
      setDocumentsLoading(false);
    }
  }, []);

  useEffect(() => {
    const initialLoad = window.setTimeout(() => void loadDocuments(), 0);
    return () => window.clearTimeout(initialLoad);
  }, [loadDocuments]);

  useEffect(() => {
    if (view !== "documents") return;
    const interval = window.setInterval(() => void loadDocuments(), 10000);
    return () => window.clearInterval(interval);
  }, [view, loadDocuments]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({
      behavior: messages.length > 1 ? "smooth" : "auto",
      block: "end",
    });
  }, [messages, sending]);

  useEffect(() => {
    const area = textareaRef.current;
    if (!area) return;
    area.style.height = "auto";
    area.style.height = `${Math.min(area.scrollHeight, 180)}px`;
  }, [question]);

  useEffect(() => {
    if (view === "chat") {
      window.setTimeout(() => textareaRef.current?.focus(), 0);
    }
  }, [view]);

  /* ---------------------------------------------------------------- */
  /* Chat                                                             */
  /* ---------------------------------------------------------------- */

  async function sendMessage(
    event?: FormEvent<HTMLFormElement>,
    value?: string,
  ) {
    event?.preventDefault();
    const submittedQuestion = (value ?? question).trim();
    if (!submittedQuestion || sending) return;

    const userMessage: Message = {
      id: crypto.randomUUID(),
      role: "user",
      content: submittedQuestion,
    };

    setMessages((current) => [...current, userMessage]);
    setQuestion("");
    setSending(true);
    setNotice(null);

    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: submittedQuestion, limit: 5 }),
      });
      const data: unknown = await response.json().catch(() => null);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            data,
            "I couldn't answer that question. Please try again.",
          ),
        );
      }

      const payload = data as { answer?: unknown; sources?: unknown };

      setMessages((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content:
            typeof payload.answer === "string" && payload.answer.trim()
              ? payload.answer
              : "I couldn't find an answer in the available documents.",
          sources: Array.isArray(payload.sources)
            ? (payload.sources as Source[])
            : [],
        },
      ]);
    } catch (error) {
      setMessages((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content:
            error instanceof Error
              ? error.message
              : "Something went wrong. Please try again.",
          isError: true,
        },
      ]);
    } finally {
      setSending(false);
      window.setTimeout(() => textareaRef.current?.focus(), 50);
    }
  }

  function handleComposerKeyDown(
    event: ReactKeyboardEvent<HTMLTextAreaElement>,
  ) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void sendMessage(undefined, question);
    }
  }

  function startNewChat() {
    setMessages([]);
    setQuestion("");
    setNotice(null);
    setView("chat");
    setSidebarOpen(false);
    window.setTimeout(() => textareaRef.current?.focus(), 50);
  }

  function chooseSuggestion(prompt: string) {
    void sendMessage(undefined, prompt);
  }

  function retryLastQuestion() {
    const lastUser = [...messages].reverse().find((m) => m.role === "user");
    if (!lastUser) return;
    setMessages((current) => current.filter((m) => m.id !== lastUser.id && m.role !== "assistant"));
    void sendMessage(undefined, lastUser.content);
  }

  async function copyMessage(id: string, content: string) {
    try {
      await navigator.clipboard.writeText(content);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(null), 1500);
    } catch {
      // Clipboard may be unavailable; silently no-op.
    }
  }

  /* ---------------------------------------------------------------- */
  /* Upload                                                           */
  /* ---------------------------------------------------------------- */

  const uploadDocument = useCallback(
    async (file: File) => {
      if (!isPdf(file)) {
        setNotice({ tone: "error", text: "Please choose a PDF file." });
        return;
      }
      if (uploading) return;

      setUploading(true);
      setNotice(null);

      try {
        const formData = new FormData();
        formData.append("file", file);

        const response = await fetch("/api/documents/upload", {
          method: "POST",
          body: formData,
        });
        const data: unknown = await response.json().catch(() => null);

        if (!response.ok) {
          throw new Error(
            getErrorMessage(data, "We couldn't upload that document."),
          );
        }

        setNotice({
          tone: "info",
          text: `${file.name} was uploaded. It will be ready to use once preparation is complete.`,
        });
        if (fileInputRef.current) fileInputRef.current.value = "";
        await loadDocuments();
      } catch (error) {
        setNotice({
          tone: "error",
          text:
            error instanceof Error
              ? error.message
              : "The upload failed. Please try again.",
        });
      } finally {
        setUploading(false);
      }
    },
    [loadDocuments, uploading],
  );

  function handleFileChange(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) void uploadDocument(file);
  }

  function handleDrop(event: ReactDragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(false);
    const file = event.dataTransfer.files?.[0];
    if (file) void uploadDocument(file);
  }

  function handleDragEnter(event: ReactDragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(true);
  }

  function handleDragLeave(event: ReactDragEvent<HTMLDivElement>) {
    event.preventDefault();
    const related = event.relatedTarget as Node | null;
    if (!related || !event.currentTarget.contains(related)) {
      setDragActive(false);
    }
  }

  /* ---------------------------------------------------------------- */
  /* Derived                                                          */
  /* ---------------------------------------------------------------- */

  const visibleDocuments = documents.filter((document) =>
    document.filename.toLowerCase().includes(searchTerm.trim().toLowerCase()),
  );

  const readyCount = documents.filter(
    (document) =>
      documentLabel(document.job_status || document.status) === "Ready",
  ).length;

  /* ---------------------------------------------------------------- */
  /* Render                                                           */
  /* ---------------------------------------------------------------- */

  return (
    <main className={`dm-app${sidebarOpen ? "" : " dm-sidebar-collapsed"}`}>
      {sidebarOpen && (
        <button
          type="button"
          className="dm-mobile-backdrop"
          aria-label="Close navigation"
          onClick={() => setSidebarOpen(false)}
          tabIndex={-1}
        />
      )}

      <aside className="dm-sidebar" aria-label="Primary">
        <div className="dm-sidebar-top">
          <button
            className="dm-brand"
            type="button"
            onClick={startNewChat}
            aria-label="DocuMindAI home"
          >
            <span className="dm-brand-mark" aria-hidden="true">
              <Icon name="spark" size={18} />
            </span>
            <span className="dm-brand-name">
              DocuMind<span>AI</span>
            </span>
          </button>
          <button
            className="dm-icon-button dm-sidebar-close"
            type="button"
            aria-label="Close navigation"
            onClick={() => setSidebarOpen(false)}
          >
            <Icon name="close" />
          </button>
        </div>

        <button className="dm-new-chat" type="button" onClick={startNewChat}>
          <Icon name="plus" size={18} />
          <span>New chat</span>
        </button>

        <nav className="dm-nav-section" aria-label="Workspace">
          <div className="dm-nav-label">Workspace</div>

          <button
            className={`dm-nav-item${view === "chat" ? " active" : ""}`}
            type="button"
            onClick={() => {
              setView("chat");
              setSidebarOpen(false);
            }}
            aria-current={view === "chat" ? "page" : undefined}
          >
            <Icon name="message" />
            <span>AI assistant</span>
          </button>

          <button
            className={`dm-nav-item${view === "documents" ? " active" : ""}`}
            type="button"
            onClick={() => {
              setView("documents");
              setSidebarOpen(false);
              void loadDocuments();
            }}
            aria-current={view === "documents" ? "page" : undefined}
          >
            <Icon name="folder" />
            <span>My documents</span>
            {documents.length > 0 && (
              <span className="dm-nav-count" aria-hidden="true">
                {documents.length}
              </span>
            )}
          </button>
        </nav>

        <div className="dm-sidebar-note">
          <div className="dm-note-icon">
            <Icon name="spark" size={16} />
          </div>
          <div>
            <strong>Your firm&apos;s knowledge</strong>
            <p>Ask questions and find answers across your documents.</p>
          </div>
        </div>

        <div className="dm-sidebar-bottom">
          <div className="dm-user-card">
            <div className="dm-avatar" aria-hidden="true">
              {initials}
            </div>
            <div className="dm-user-details">
              <strong title={profile.full_name}>{profile.full_name}</strong>
              <span title={profile.email}>{profile.email}</span>
            </div>
            <button
              className="dm-icon-button dm-logout"
              type="button"
              onClick={onLogout}
              aria-label="Sign out"
              title="Sign out"
            >
              <Icon name="logout" size={17} />
            </button>
          </div>
        </div>
      </aside>

      <section className="dm-main">
        <header className="dm-topbar">
          <div className="dm-topbar-left">
            <button
              className="dm-icon-button dm-menu-button"
              type="button"
              onClick={() => setSidebarOpen((open) => !open)}
              aria-label={sidebarOpen ? "Close navigation" : "Open navigation"}
              aria-expanded={sidebarOpen}
            >
              <Icon name="menu" />
            </button>
            <div className="dm-breadcrumb">
              <span>Workspace</span>
              <Icon name="chevron" size={14} />
              <strong>{view === "chat" ? "AI assistant" : "My documents"}</strong>
            </div>
          </div>
          <div className="dm-topbar-right">
            <span className="dm-secure-indicator">
              <span aria-hidden="true" />
              <span>Private workspace</span>
            </span>
            <div
              className="dm-topbar-avatar"
              title={profile.full_name}
              aria-hidden="true"
            >
              {initials}
            </div>
          </div>
        </header>

        {view === "chat" ? (
          <div
            className={`dm-chat-page ${hasMessages ? "has-messages" : "is-empty"}`}
          >
            {!hasMessages ? (
              <div className="dm-welcome">
                <div className="dm-welcome-symbol" aria-hidden="true">
                  <Icon name="spark" size={22} />
                </div>
                <p className="dm-eyebrow">Your firm&apos;s AI assistant</p>
                <h1>Good day, {firstName}.</h1>
                <p className="dm-welcome-copy">
                  Your documents hold the details. I help you find them. Ask a
                  question or choose a place to start.
                </p>

                <div className="dm-suggestions">
                  {SUGGESTIONS.map((suggestion) => (
                    <button
                      className="dm-suggestion"
                      type="button"
                      key={suggestion.title}
                      onClick={() => chooseSuggestion(suggestion.prompt)}
                      disabled={sending}
                    >
                      <span className="dm-suggestion-icon" aria-hidden="true">
                        <Icon name={suggestion.icon as IconName} size={17} />
                      </span>
                      <span className="dm-suggestion-content">
                        <strong>{suggestion.title}</strong>
                        <small>{suggestion.description}</small>
                      </span>
                      <Icon name="chevron" size={16} />
                    </button>
                  ))}
                </div>

                {documents.length === 0 && (
                  <button
                    className="dm-first-upload"
                    type="button"
                    onClick={() => {
                      setView("documents");
                      setSidebarOpen(false);
                    }}
                  >
                    <span className="dm-upload-small" aria-hidden="true">
                      <Icon name="folder" size={17} />
                    </span>
                    <span>
                      <strong>Add your first document</strong>
                      <small>Upload a PDF to start exploring your firm&apos;s knowledge</small>
                    </span>
                    <Icon name="chevron" size={16} />
                  </button>
                )}
              </div>
            ) : (
              <div className="dm-message-scroll">
                <div className="dm-message-column">
                  {messages.map((message) => (
                    <MessageRow
                      key={message.id}
                      message={message}
                      copied={copiedId === message.id}
                      onCopy={() => void copyMessage(message.id, message.content)}
                      onRetry={
                        message.isError ? retryLastQuestion : undefined
                      }
                    />
                  ))}
                  {sending && <ThinkingRow />}
                  <div ref={bottomRef} />
                </div>
              </div>
            )}

            <div className="dm-composer-area">
              <form
                className="dm-composer"
                onSubmit={(event) => void sendMessage(event)}
              >
                <textarea
                  ref={textareaRef}
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  onKeyDown={handleComposerKeyDown}
                  placeholder="Message DocuMindAI…"
                  rows={1}
                  aria-label="Message DocuMindAI"
                  disabled={sending}
                />
                <div className="dm-composer-toolbar">
                  <button
                    type="button"
                    className="dm-attach-button"
                    onClick={() => {
                      setView("documents");
                      setSidebarOpen(false);
                    }}
                    title="Open your documents"
                  >
                    <Icon name="paperclip" size={18} />
                    <span>Documents</span>
                  </button>
                  <div className="dm-composer-actions">
                    <span className="dm-enter-hint">
                      Enter to send · Shift+Enter for new line
                    </span>
                    <button
                      type="submit"
                      className="dm-send-button"
                      disabled={!question.trim() || sending}
                      aria-label="Send message"
                    >
                      <Icon name="arrow" size={19} />
                    </button>
                  </div>
                </div>
              </form>
              <p className="dm-disclaimer">
                DocuMindAI can make mistakes. Verify important information
                against the original documents.
              </p>
            </div>
          </div>
        ) : (
          <div className="dm-documents-page">
            <div className="dm-documents-heading">
              <div>
                <p className="dm-eyebrow">Your workspace</p>
                <h1>My documents</h1>
                <p>Keep your firm&apos;s knowledge together and ready to explore.</p>
              </div>
              <button
                className="dm-primary-button"
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={uploading}
              >
                <Icon name="plus" size={17} />
                <span>Upload PDF</span>
              </button>
            </div>

            <input
              ref={fileInputRef}
              type="file"
              accept={ACCEPTED_FILE_TYPES}
              onChange={handleFileChange}
              className="dm-hidden-upload"
              aria-label="Choose a PDF document"
            />

            <div
              className="dm-library-toolbar"
              onDragEnter={handleDragEnter}
              onDragOver={(event) => event.preventDefault()}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              style={
                dragActive
                  ? {
                      outline: "2px dashed var(--green-800)",
                      outlineOffset: "-4px",
                      background: "var(--green-50)",
                      borderRadius: "var(--radius)",
                    }
                  : undefined
              }
            >
              <label className="dm-document-search" htmlFor="dm-doc-search">
                <Icon name="search" size={18} />
                <input
                  id="dm-doc-search"
                  type="search"
                  value={searchTerm}
                  onChange={(event) => setSearchTerm(event.target.value)}
                  placeholder="Search documents…"
                  aria-label="Search documents"
                />
              </label>
              <button
                className="dm-secondary-button"
                type="button"
                onClick={() => void loadDocuments()}
                disabled={documentsLoading}
              >
                <Icon name="refresh" size={16} />
                <span>Refresh</span>
              </button>
            </div>

            {notice && (
              <div
                className="dm-notice"
                role={notice.tone === "error" ? "alert" : "status"}
              >
                <span>{notice.text}</span>
                <button
                  type="button"
                  onClick={() => setNotice(null)}
                  aria-label="Dismiss message"
                >
                  <Icon name="close" size={15} />
                </button>
              </div>
            )}

            {documentsError ? (
              <div className="dm-state-card dm-error-state" role="alert">
                <strong>We couldn&apos;t load your documents</strong>
                <p>{documentsError}</p>
                <button
                  className="dm-secondary-button"
                  type="button"
                  onClick={() => void loadDocuments()}
                  disabled={documentsLoading}
                >
                  Try again
                </button>
              </div>
            ) : documentsLoading && documents.length === 0 ? (
              <div className="dm-document-table-wrap" aria-busy="true">
                <div className="dm-library-summary">
                  <Skeleton width={96} height={10} />
                  <Skeleton width={64} height={10} />
                </div>
                {[0, 1, 2].map((i) => (
                  <div className="dm-document-row" key={i}>
                    <Skeleton width={36} height={36} radius="var(--radius-sm)" />
                    <div className="dm-document-info" style={{ gap: 6 }}>
                      <Skeleton width="60%" height={12} />
                      <Skeleton width="30%" height={10} />
                    </div>
                    <Skeleton width={52} height={10} />
                    <Skeleton width={88} height={22} radius="var(--radius-full)" />
                  </div>
                ))}
              </div>
            ) : visibleDocuments.length === 0 ? (
              <EmptyState
                icon={<Icon name="folder" size={22} />}
                title={
                  searchTerm ? "No matching documents" : "No documents yet"
                }
                copy={
                  searchTerm
                    ? "Try another search term."
                    : "Upload your first PDF and start asking questions about your firm's records."
                }
                action={
                  !searchTerm ? (
                    <button
                      className="dm-primary-button"
                      type="button"
                      onClick={() => fileInputRef.current?.click()}
                      disabled={uploading}
                    >
                      <Icon name="plus" size={17} />
                      <span>Upload a PDF</span>
                    </button>
                  ) : null
                }
              />
            ) : (
              <>
                <div className="dm-document-table-wrap">
                  <div className="dm-library-summary">
                    <span>
                      {visibleDocuments.length}{" "}
                      {visibleDocuments.length === 1 ? "document" : "documents"}
                    </span>
                    <span>
                      {readyCount} ready
                      {searchTerm ? " · filtered" : ""}
                    </span>
                  </div>

                  <div className="dm-document-list">
                    {visibleDocuments.map((document) => {
                      const label = documentLabel(
                        document.job_status || document.status,
                      );
                      return (
                        <div className="dm-document-row" key={document.id}>
                          <div
                            className="dm-document-file-icon"
                            aria-hidden="true"
                          >
                            <Icon name="file" size={20} />
                          </div>
                          <div className="dm-document-info">
                            <strong title={document.filename}>
                              {document.filename}
                            </strong>
                            <span>Added {formatDate(document.created_at)}</span>
                          </div>
                          <div className="dm-document-pages">
                            {document.total_pages || 0}{" "}
                            {document.total_pages === 1 ? "page" : "pages"}
                          </div>
                          <Badge tone={documentBadgeTone(label)}>{label}</Badge>
                        </div>
                      );
                    })}
                  </div>
                </div>
                <p className="dm-library-footnote">
                  Documents refresh automatically while you are on this page.
                  PDFs only — your documents are private to your workspace.
                </p>
              </>
            )}

            {uploading && (
              <div className="dm-upload-progress" role="status">
                Uploading your document…
              </div>
            )}
          </div>
        )}
      </section>
    </main>
  );
}

/* -------------------------------------------------------------------- */
/* Row components                                                        */
/* -------------------------------------------------------------------- */

function MessageRow({
  message,
  copied,
  onCopy,
  onRetry,
}: {
  message: Message;
  copied: boolean;
  onCopy: () => void;
  onRetry?: () => void;
}) {
  if (message.role === "user") {
    return (
      <article className="dm-message dm-message-user">
        <div className="dm-message-body">
          <div className="dm-message-text">{message.content}</div>
        </div>
      </article>
    );
  }

  return (
    <article
      className="dm-message dm-message-assistant"
      aria-live={message.isError ? "assertive" : "off"}
    >
      <div className="dm-assistant-avatar" aria-hidden="true">
        <Icon name="spark" size={15} />
      </div>
      <div className="dm-message-body">
        <div className="dm-message-author">DocuMindAI</div>
        <div className="dm-message-text">{message.content}</div>

        {message.sources && message.sources.length > 0 && (
          <div className="dm-sources">
            <div className="dm-sources-heading">Sources</div>
            <div className="dm-source-list">
              {message.sources.map((source, index) => (
                <span
                  className="dm-source"
                  key={`${source.document_id}-${source.page_number}-${index}`}
                  title={`${source.filename}, page ${source.page_number}`}
                >
                  <span className="dm-source-file" aria-hidden="true">
                    <Icon name="file" size={13} />
                  </span>
                  <span className="dm-source-name">{source.filename}</span>
                  <span className="dm-source-page">p. {source.page_number}</span>
                </span>
              ))}
            </div>
          </div>
        )}

        <div className="dm-message-actions">
          <button
            type="button"
            className="dm-message-action"
            onClick={onCopy}
            aria-label="Copy answer"
          >
            <Icon name="copy" size={13} />
            <span>{copied ? "Copied" : "Copy"}</span>
          </button>
          {onRetry && (
            <button
              type="button"
              className="dm-message-action"
              onClick={onRetry}
              aria-label="Retry"
            >
              <Icon name="refresh" size={13} />
              <span>Retry</span>
            </button>
          )}
        </div>
      </div>
    </article>
  );
}

function ThinkingRow() {
  return (
    <article
      className="dm-message dm-message-assistant"
      aria-live="polite"
      aria-label="DocuMindAI is thinking"
    >
      <div className="dm-assistant-avatar" aria-hidden="true">
        <Icon name="spark" size={15} />
      </div>
      <div className="dm-message-body">
        <div className="dm-message-author">DocuMindAI</div>
        <div className="dm-thinking" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>
      </div>
    </article>
  );
}