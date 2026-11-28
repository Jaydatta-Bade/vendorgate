import { useEffect, useMemo, useState } from "react";

import { Api } from "./api";
import { NewRequest } from "./components/NewRequest";
import { RequestPage } from "./components/RequestPage";
import { SignIn } from "./components/SignIn";
import { type Identity, loadIdentity, saveIdentity } from "./session";

/** Hash routes keep the static serving trivial: #/ and #/requests/<id>. */
function currentRoute(): { requestId: string | null } {
  const match = /^#\/requests\/([0-9a-f-]{36})$/i.exec(window.location.hash);
  return { requestId: match?.[1] ?? null };
}

export function App() {
  const [identity, setIdentity] = useState<Identity | null>(loadIdentity);
  const [route, setRoute] = useState(currentRoute);

  useEffect(() => {
    const onHash = () => setRoute(currentRoute());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const api = useMemo(() => (identity ? new Api(identity.token) : null), [identity]);

  const signIn = (next: Identity | null) => {
    saveIdentity(next);
    setIdentity(next);
  };

  return (
    <>
      <header className="masthead">
        <a className="wordmark" href="#/">
          <svg aria-hidden="true" viewBox="0 0 32 32" width="22" height="22">
            <path d="M9 7v18M23 7v18M9 16h14" />
          </svg>
          VendorGate
        </a>
        {identity && (
          <div className="whoami">
            <span>
              {identity.sub} <span className="muted">({identity.roles.join(", ") || "no roles"})</span>
            </span>
            <button type="button" className="link" onClick={() => signIn(null)}>
              Sign out
            </button>
          </div>
        )}
      </header>
      <main>
        {!identity || !api ? (
          <SignIn onSignIn={signIn} />
        ) : route.requestId ? (
          <RequestPage key={route.requestId} api={api} identity={identity} requestId={route.requestId} onExpired={() => signIn(null)} />
        ) : (
          <NewRequest api={api} identity={identity} />
        )}
      </main>
    </>
  );
}
