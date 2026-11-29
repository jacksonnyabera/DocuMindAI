import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";

const TOKEN_COOKIE = "documind_access";
const PROFILE_COOKIE = "documind_profile";

type RouteContext = {
  params: Promise<{ path: string[] }>;
};

function backendUrl(): string {
  return (
    process.env.BACKEND_INTERNAL_URL?.replace(/\/+$/, "") ||
    "http://127.0.0.1:8000"
  );
}

function cookieOptions(maxAge: number) {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax" as const,
    path: "/",
    maxAge,
  };
}

function clearCookie(response: NextResponse, name: string) {
  response.cookies.set(name, "", cookieOptions(0));
}

async function proxy(
  request: NextRequest,
  context: RouteContext,
): Promise<NextResponse> {
  const { path } = await context.params;
  const endpoint = path.join("/");
  const cookieStore = await cookies();

  /* ---------------------------------------------------------------- */
  /* Session                                                          */
  /* ---------------------------------------------------------------- */

  if (endpoint === "auth/session" && request.method === "GET") {
    const token = cookieStore.get(TOKEN_COOKIE)?.value;
    const profileValue = cookieStore.get(PROFILE_COOKIE)?.value;

    if (!token || !profileValue) {
      const response = NextResponse.json({
        authenticated: false,
        profile: null,
      });
      response.headers.set("cache-control", "no-store");
      return response;
    }

    try {
      const profile: unknown = JSON.parse(
        Buffer.from(profileValue, "base64url").toString("utf8"),
      );

      if (
        !profile ||
        typeof profile !== "object" ||
        !("email" in profile) ||
        typeof (profile as { email: unknown }).email !== "string"
      ) {
        throw new Error("Invalid profile payload.");
      }

      const response = NextResponse.json({
        authenticated: true,
        profile,
      });
      response.headers.set("cache-control", "no-store");
      return response;
    } catch {
      const response = NextResponse.json({
        authenticated: false,
        profile: null,
      });
      response.headers.set("cache-control", "no-store");
      // Corrupt profile cookie is unusable — clear it along with the token.
      clearCookie(response, TOKEN_COOKIE);
      clearCookie(response, PROFILE_COOKIE);
      return response;
    }
  }

  /* ---------------------------------------------------------------- */
  /* Logout                                                           */
  /* ---------------------------------------------------------------- */

  if (endpoint === "auth/logout" && request.method === "POST") {
    const response = NextResponse.json({ message: "Logged out." });
    clearCookie(response, TOKEN_COOKIE);
    clearCookie(response, PROFILE_COOKIE);
    response.headers.set("cache-control", "no-store");
    return response;
  }

  /* ---------------------------------------------------------------- */
  /* Generic proxy                                                    */
  /* ---------------------------------------------------------------- */

  const target = `${backendUrl()}/${path
    .map((part) => encodeURIComponent(part))
    .join("/")}${request.nextUrl.search}`;

  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  const accept = request.headers.get("accept");
  const range = request.headers.get("range");

  if (contentType) headers.set("content-type", contentType);
  if (accept) headers.set("accept", accept);
  else headers.set("accept", "application/json");
  if (range) headers.set("range", range);

  const accessToken = cookieStore.get(TOKEN_COOKIE)?.value;
  if (accessToken) {
    headers.set("authorization", `Bearer ${accessToken}`);
  }

  const method = request.method;
  const hasBody = method !== "GET" && method !== "HEAD";
  const body = hasBody ? await request.arrayBuffer() : undefined;

  let backendResponse: Response;

  try {
    backendResponse = await fetch(target, {
      method,
      headers,
      body,
      cache: "no-store",
      // Required in Node 18/20 when forwarding a streaming body ourselves;
      // we already buffered it via arrayBuffer(), so this is safe.
      // @ts-expect-error — `duplex` is valid at runtime but missing from lib.dom types.
      duplex: hasBody ? "half" : undefined,
    });
  } catch {
    return NextResponse.json(
      { detail: "The backend service is unavailable." },
      { status: 502, headers: { "cache-control": "no-store" } },
    );
  }

  /* ---------------------------------------------------------------- */
  /* Auth endpoints — rotate cookies and strip the token from the body */
  /* ---------------------------------------------------------------- */

  const isAuthentication =
    endpoint === "auth/login" || endpoint === "auth/register";

  if (isAuthentication && backendResponse.ok) {
    let result: Record<string, unknown>;

    try {
      result = (await backendResponse.json()) as Record<string, unknown>;
    } catch {
      return NextResponse.json(
        { detail: "The authentication response was unreadable." },
        { status: 502, headers: { "cache-control": "no-store" } },
      );
    }

    if (
      typeof result.access_token !== "string" ||
      !result.access_token ||
      typeof result.expires_in !== "number" ||
      !Number.isFinite(result.expires_in)
    ) {
      return NextResponse.json(
        { detail: "The authentication response was invalid." },
        { status: 502, headers: { "cache-control": "no-store" } },
      );
    }

    const {
      access_token: token,
      expires_in: expiresIn,
      ...profile
    } = result;
    const maxAge = Math.max(0, Math.floor(expiresIn));

    const response = NextResponse.json(profile, {
      status: backendResponse.status,
    });

    response.cookies.set(TOKEN_COOKIE, token, cookieOptions(maxAge));
    response.cookies.set(
      PROFILE_COOKIE,
      Buffer.from(JSON.stringify(profile)).toString("base64url"),
      cookieOptions(maxAge),
    );
    response.headers.set("cache-control", "no-store");
    return response;
  }

  /* ---------------------------------------------------------------- */
  /* Streaming passthrough                                            */
  /* ---------------------------------------------------------------- */

  const responseHeaders = new Headers();
  const responseContentType = backendResponse.headers.get("content-type");
  const contentDisposition = backendResponse.headers.get("content-disposition");
  const contentLength = backendResponse.headers.get("content-length");

  if (responseContentType) {
    responseHeaders.set("content-type", responseContentType);
  }
  if (contentDisposition) {
    responseHeaders.set("content-disposition", contentDisposition);
  }
  if (contentLength) {
    responseHeaders.set("content-length", contentLength);
  }
  responseHeaders.set("cache-control", "no-store");

  // An expired or revoked token surfaces as 401 — proactively clear cookies
  // so the next /api/auth/session call returns { authenticated: false }
  // instead of replaying the stale profile forever.
  if (backendResponse.status === 401) {
    const response = new NextResponse(backendResponse.body, {
      status: 401,
      headers: responseHeaders,
    });
    clearCookie(response, TOKEN_COOKIE);
    clearCookie(response, PROFILE_COOKIE);
    return response;
  }

  return new NextResponse(backendResponse.body, {
    status: backendResponse.status,
    headers: responseHeaders,
  });
}

export async function GET(request: NextRequest, context: RouteContext) {
  return proxy(request, context);
}

export async function POST(request: NextRequest, context: RouteContext) {
  return proxy(request, context);
}

export async function PUT(request: NextRequest, context: RouteContext) {
  return proxy(request, context);
}

export async function PATCH(request: NextRequest, context: RouteContext) {
  return proxy(request, context);
}

export async function DELETE(request: NextRequest, context: RouteContext) {
  return proxy(request, context);
}