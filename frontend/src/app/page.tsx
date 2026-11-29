"use client";

import Workspace from "@/components/Workspace";
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";

/* -------------------------------------------------------------------- */
/* Types                                                                 */
/* -------------------------------------------------------------------- */

type Profile = {
  user_id: string;
  organization_id: string;
  full_name: string;
  email: string;
  role: string;
};

type AuthMode = "login" | "register";

type FieldName =
  | "organizationName"
  | "fullName"
  | "email"
  | "password";

type FieldErrors = Partial<Record<FieldName, string>>;

/* -------------------------------------------------------------------- */
/* Utilities                                                             */
/* -------------------------------------------------------------------- */

function readableError(data: unknown): string {
  if (
    typeof data === "object" &&
    data !== null &&
    "detail" in data &&
    typeof (data as { detail: unknown }).detail === "string"
  ) {
    return (data as { detail: string }).detail;
  }

  return "Something went wrong. Please try again.";
}

function initials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function passwordStrength(password: string): {
  score: 0 | 1 | 2 | 3 | 4;
  label: string;
} {
  if (password.length === 0) return { score: 0, label: "" };

  let score = 0;
  if (password.length >= 8) score += 1;
  if (password.length >= 12) score += 1;
  if (/[a-z]/.test(password) && /[A-Z]/.test(password)) score += 1;
  if (/\d/.test(password)) score += 1;
  if (/[^A-Za-z0-9]/.test(password)) score += 1;

  const clamped = Math.min(score, 4) as 0 | 1 | 2 | 3 | 4;
  const labels = ["", "Weak", "Fair", "Good", "Strong"] as const;
  return { score: clamped, label: labels[clamped] };
}

function isEmailValid(value: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());
}

/* -------------------------------------------------------------------- */
/* Component                                                             */
/* -------------------------------------------------------------------- */

export default function Home() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [checkingSession, setCheckingSession] = useState(true);

  const [mode, setMode] = useState<AuthMode>("login");
  const [organizationName, setOrganizationName] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [touched, setTouched] = useState<Partial<Record<FieldName, boolean>>>({});

  const organizationRef = useRef<HTMLInputElement>(null);
  const fullNameRef = useRef<HTMLInputElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const fieldIds = {
    organizationName: useId(),
    fullName: useId(),
    email: useId(),
    password: useId(),
    strength: useId(),
  };

  /* ---------------------------------------------------------------- */
  /* Session restore                                                   */
  /* ---------------------------------------------------------------- */

  useEffect(() => {
    let active = true;

    async function restoreSession() {
      try {
        const response = await fetch("/api/auth/session", {
          cache: "no-store",
        });

        if (!response.ok) return;

        const data = await response.json();

        if (active && data.authenticated && data.profile) {
          setProfile(data.profile as Profile);
        }
      } catch {
        // A missing or expired session simply returns the user to sign-in.
      } finally {
        if (active) setCheckingSession(false);
      }
    }

    void restoreSession();

    return () => {
      active = false;
    };
  }, []);

  /* ---------------------------------------------------------------- */
  /* Live validation                                                   */
  /* ---------------------------------------------------------------- */

  const liveErrors = useMemo<FieldErrors>(() => {
    const next: FieldErrors = {};

    if (mode === "register") {
      if (organizationName.trim().length > 0 && organizationName.trim().length < 2) {
        next.organizationName = "Enter at least 2 characters.";
      }
      if (fullName.trim().length > 0 && fullName.trim().length < 2) {
        next.fullName = "Enter at least 2 characters.";
      }
    }

    if (email.trim().length > 0 && !isEmailValid(email)) {
      next.email = "Enter a valid email address.";
    }

    if (password.length > 0 && password.length < 8) {
      next.password = "Use at least 8 characters.";
    }

    return next;
  }, [mode, organizationName, fullName, email, password]);

  function errorFor(field: FieldName): string {
    if (!touched[field]) return "";
    return fieldErrors[field] ?? liveErrors[field] ?? "";
  }

  function markTouched(field: FieldName) {
    setTouched((prev) => (prev[field] ? prev : { ...prev, [field]: true }));
  }

  /* ---------------------------------------------------------------- */
  /* Mode switch                                                       */
  /* ---------------------------------------------------------------- */

  const switchMode = useCallback((next: AuthMode) => {
    setMode(next);
    setFormError("");
    setFieldErrors({});
    setTouched({});
    setPassword("");
    setShowPassword(false);
    // Focus the first visible field of the new mode after paint.
    window.setTimeout(() => {
      if (next === "register") organizationRef.current?.focus();
      else emailRef.current?.focus();
    }, 0);
  }, []);

  /* ---------------------------------------------------------------- */
  /* Submit                                                            */
  /* ---------------------------------------------------------------- */

  function validateAll(): FieldErrors {
    const next: FieldErrors = {};

    if (mode === "register") {
      if (organizationName.trim().length < 2) {
        next.organizationName = "Enter at least 2 characters.";
      }
      if (fullName.trim().length < 2) {
        next.fullName = "Enter at least 2 characters.";
      }
    }

    if (!isEmailValid(email)) {
      next.email = "Enter a valid email address.";
    }

    if (password.length < 8) {
      next.password = "Use at least 8 characters.";
    }

    return next;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;

    const found = validateAll();
    if (Object.keys(found).length > 0) {
      setFieldErrors(found);
      setTouched({
        organizationName: true,
        fullName: true,
        email: true,
        password: true,
      });
      setFormError("Please fix the highlighted fields.");
      const first = (Object.keys(found) as FieldName[])[0];
      if (first === "organizationName") organizationRef.current?.focus();
      else if (first === "fullName") fullNameRef.current?.focus();
      else if (first === "email") emailRef.current?.focus();
      else passwordRef.current?.focus();
      return;
    }

    setSubmitting(true);
    setFormError("");
    setFieldErrors({});

    try {
      let response: Response;

      if (mode === "register") {
        response = await fetch("/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            organization_name: organizationName.trim(),
            full_name: fullName.trim(),
            email: email.trim(),
            password,
          }),
        });
      } else {
        const form = new URLSearchParams();
        form.set("username", email.trim());
        form.set("password", password);

        response = await fetch("/api/auth/login", {
          method: "POST",
          headers: {
            "Content-Type": "application/x-www-form-urlencoded",
          },
          body: form.toString(),
        });
      }

      const data: unknown = await response.json().catch(() => ({}));

      if (!response.ok) {
        throw new Error(readableError(data));
      }

      setProfile(data as Profile);
      setPassword("");
      setShowPassword(false);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "Authentication failed.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  /* ---------------------------------------------------------------- */
  /* Logout                                                            */
  /* ---------------------------------------------------------------- */

  const handleLogout = useCallback(async () => {
    try {
      await fetch("/api/auth/logout", { method: "POST" });
    } catch {
      // Signing out locally is still useful even if the network call fails.
    } finally {
      setProfile(null);
      setMode("login");
      setOrganizationName("");
      setFullName("");
      setEmail("");
      setPassword("");
      setShowPassword(false);
      setFormError("");
      setFieldErrors({});
      setTouched({});
    }
  }, []);

  /* ---------------------------------------------------------------- */
  /* Loading / workspace                                               */
  /* ---------------------------------------------------------------- */

  if (checkingSession) {
    return (
      <main className="dm-auth-loading" aria-busy="true" aria-live="polite">
        <div className="dm-auth-loading-mark" aria-hidden="true">
          D
        </div>
        <p>Preparing your workspace…</p>
      </main>
    );
  }

  if (profile) {
    return (
      <Workspace
        profile={profile}
        onLogout={handleLogout}
        initials={initials(profile.full_name)}
      />
    );
  }

  /* ---------------------------------------------------------------- */
  /* Auth screen                                                       */
  /* ---------------------------------------------------------------- */

  const isRegister = mode === "register";
  const strength = isRegister ? passwordStrength(password) : null;

  return (
    <main className="dm-auth-shell">
      {/* Brand panel */}
      <aside className="dm-auth-brand">
        <div className="dm-auth-brand-inner">
          <div className="dm-auth-logo">
            <span className="dm-auth-logo-mark" aria-hidden="true">
              D
            </span>
            <span className="dm-auth-logo-text">
              DocuMind<span>AI</span>
            </span>
          </div>

          <div className="dm-auth-brand-copyblock">
            <p className="dm-auth-eyebrow">Knowledge, connected</p>
            <h1 className="dm-auth-headline">
              Your documents.
              <br />
              Answers you can trust.
            </h1>
            <p className="dm-auth-lede">
              Turn contracts, financials and firm knowledge into clear,
              cited answers — grounded in the documents your team already
              holds.
            </p>

            <ul className="dm-auth-features">
              <li>
                <span className="dm-auth-check" aria-hidden="true">
                  <svg viewBox="0 0 16 16" width="11" height="11" fill="none">
                    <path
                      d="M3 8.5 6.5 12 13 5"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
                Private to your organization
              </li>
              <li>
                <span className="dm-auth-check" aria-hidden="true">
                  <svg viewBox="0 0 16 16" width="11" height="11" fill="none">
                    <path
                      d="M3 8.5 6.5 12 13 5"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
                Every answer cites its source and page
              </li>
              <li>
                <span className="dm-auth-check" aria-hidden="true">
                  <svg viewBox="0 0 16 16" width="11" height="11" fill="none">
                    <path
                      d="M3 8.5 6.5 12 13 5"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
                Built for accounting firms
              </li>
            </ul>
          </div>

          <p className="dm-auth-brand-foot">© 2026 DocuMindAI</p>
        </div>
      </aside>

      {/* Form panel */}
      <section className="dm-auth-panel">
        <div className="dm-auth-card">
          <div className="dm-auth-mobile-logo">
            <span className="dm-auth-logo-mark" aria-hidden="true">
              D
            </span>
            <span className="dm-auth-logo-text">
              DocuMind<span>AI</span>
            </span>
          </div>

          <header className="dm-auth-header">
            <p className="dm-auth-eyebrow">
              {isRegister ? "Get started" : "Welcome back"}
            </p>
            <h2>
              {isRegister
                ? "Create your workspace"
                : "Sign in to your workspace"}
            </h2>
            <p>
              {isRegister
                ? "Set up your organization and owner account. It only takes a minute."
                : "Enter your account details to continue."}
            </p>
          </header>

          <div
            className="dm-auth-tabs"
            role="tablist"
            aria-label="Authentication mode"
          >
            <button
              type="button"
              role="tab"
              aria-selected={!isRegister}
              className={
                !isRegister ? "dm-auth-tab is-active" : "dm-auth-tab"
              }
              onClick={() => switchMode("login")}
              disabled={submitting}
            >
              Sign in
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={isRegister}
              className={
                isRegister ? "dm-auth-tab is-active" : "dm-auth-tab"
              }
              onClick={() => switchMode("register")}
              disabled={submitting}
            >
              Create account
            </button>
          </div>

          <form
            onSubmit={handleSubmit}
            className="dm-auth-form"
            noValidate
            aria-busy={submitting}
          >
            {isRegister && (
              <>
                <div className="dm-field">
                  <label htmlFor={fieldIds.organizationName}>
                    Organization name
                  </label>
                  <input
                    id={fieldIds.organizationName}
                    ref={organizationRef}
                    name="organization"
                    type="text"
                    placeholder="Your company or team"
                    value={organizationName}
                    onChange={(event) =>
                      setOrganizationName(event.target.value)
                    }
                    onBlur={() => markTouched("organizationName")}
                    autoComplete="organization"
                    required
                    disabled={submitting}
                    aria-invalid={Boolean(errorFor("organizationName"))}
                    aria-describedby={
                      errorFor("organizationName")
                        ? `${fieldIds.organizationName}-error`
                        : undefined
                    }
                  />
                  {errorFor("organizationName") && (
                    <p
                      className="dm-field-error"
                      id={`${fieldIds.organizationName}-error`}
                    >
                      {errorFor("organizationName")}
                    </p>
                  )}
                </div>

                <div className="dm-field">
                  <label htmlFor={fieldIds.fullName}>Full name</label>
                  <input
                    id={fieldIds.fullName}
                    ref={fullNameRef}
                    name="fullName"
                    type="text"
                    placeholder="Your full name"
                    value={fullName}
                    onChange={(event) => setFullName(event.target.value)}
                    onBlur={() => markTouched("fullName")}
                    autoComplete="name"
                    required
                    disabled={submitting}
                    aria-invalid={Boolean(errorFor("fullName"))}
                    aria-describedby={
                      errorFor("fullName")
                        ? `${fieldIds.fullName}-error`
                        : undefined
                    }
                  />
                  {errorFor("fullName") && (
                    <p
                      className="dm-field-error"
                      id={`${fieldIds.fullName}-error`}
                    >
                      {errorFor("fullName")}
                    </p>
                  )}
                </div>
              </>
            )}

            <div className="dm-field">
              <label htmlFor={fieldIds.email}>Email address</label>
              <input
                id={fieldIds.email}
                ref={emailRef}
                name="email"
                type="email"
                inputMode="email"
                placeholder="you@company.com"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                onBlur={() => markTouched("email")}
                autoComplete="email"
                required
                disabled={submitting}
                aria-invalid={Boolean(errorFor("email"))}
                aria-describedby={
                  errorFor("email") ? `${fieldIds.email}-error` : undefined
                }
              />
              {errorFor("email") && (
                <p className="dm-field-error" id={`${fieldIds.email}-error`}>
                  {errorFor("email")}
                </p>
              )}
            </div>

            <div className="dm-field">
              <div className="dm-field-labelrow">
                <label htmlFor={fieldIds.password}>Password</label>
                {!isRegister && (
                  <span className="dm-field-hint">At least 8 characters</span>
                )}
              </div>
              <div className="dm-password-wrap">
                <input
                  id={fieldIds.password}
                  ref={passwordRef}
                  name="password"
                  type={showPassword ? "text" : "password"}
                  placeholder={
                    isRegister ? "Create a password" : "Your password"
                  }
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  onBlur={() => markTouched("password")}
                  autoComplete={
                    isRegister ? "new-password" : "current-password"
                  }
                  required
                  disabled={submitting}
                  aria-invalid={Boolean(errorFor("password"))}
                  aria-describedby={
                    errorFor("password")
                      ? `${fieldIds.password}-error`
                      : isRegister && strength && strength.score > 0
                        ? fieldIds.strength
                        : undefined
                  }
                />
                <button
                  type="button"
                  className="dm-password-toggle"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  disabled={submitting}
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>

              {isRegister && strength && strength.score > 0 && (
                <div
                  className="dm-strength"
                  id={fieldIds.strength}
                  aria-hidden="true"
                >
                  <div className="dm-strength-bars">
                    {[1, 2, 3, 4].map((n) => (
                      <span
                        key={n}
                        className={
                          strength.score >= n
                            ? `dm-strength-bar is-filled is-${strength.score}`
                            : "dm-strength-bar"
                        }
                      />
                    ))}
                  </div>
                  <span className="dm-strength-label">{strength.label}</span>
                </div>
              )}

              {errorFor("password") && (
                <p
                  className="dm-field-error"
                  id={`${fieldIds.password}-error`}
                >
                  {errorFor("password")}
                </p>
              )}
            </div>

            {formError && (
              <div className="dm-auth-error" role="alert">
                <svg
                  viewBox="0 0 16 16"
                  width="14"
                  height="14"
                  fill="none"
                  aria-hidden="true"
                >
                  <circle
                    cx="8"
                    cy="8"
                    r="6.5"
                    stroke="currentColor"
                    strokeWidth="1.4"
                  />
                  <path
                    d="M8 5v3.5M8 10.6v.2"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinecap="round"
                  />
                </svg>
                <span>{formError}</span>
              </div>
            )}

            <button
              className="dm-auth-submit"
              type="submit"
              disabled={submitting}
            >
              {submitting ? (
                <>
                  <span className="dm-btn-spinner" aria-hidden="true" />
                  <span>
                    {isRegister ? "Creating workspace…" : "Signing in…"}
                  </span>
                </>
              ) : (
                <>
                  <span>
                    {isRegister ? "Create workspace" : "Sign in"}
                  </span>
                  <span className="dm-auth-submit-arrow" aria-hidden="true">
                    →
                  </span>
                </>
              )}
            </button>
          </form>

          <p className="dm-auth-footnote">
            <svg
              viewBox="0 0 16 16"
              width="12"
              height="12"
              fill="none"
              aria-hidden="true"
            >
              <rect
                x="3.5"
                y="7"
                width="9"
                height="6"
                rx="1.4"
                stroke="currentColor"
                strokeWidth="1.3"
              />
              <path
                d="M5.5 7V5.2a2.5 2.5 0 0 1 5 0V7"
                stroke="currentColor"
                strokeWidth="1.3"
              />
            </svg>
            <span>Secure authentication · Private organization workspace</span>
          </p>
        </div>
      </section>
    </main>
  );
}