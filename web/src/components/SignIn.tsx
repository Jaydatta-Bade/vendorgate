import { type FormEvent, useState } from "react";

import { type Identity, readIdentity } from "../session";

export function SignIn({ onSignIn }: { onSignIn: (identity: Identity) => void }) {
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const identity = readIdentity(token);
    if (!identity) return setError("That isn't a VendorGate token. Paste the whole output of make dev-token.");
    if (identity.expiresAt <= new Date()) return setError("That token has expired. Create a new one.");
    onSignIn(identity);
  };

  return (
    <section className="narrow">
      <h1>Sign in</h1>
      <p className="lede">
        This copy of VendorGate signs its own tokens. Create one in a terminal, then paste it here. A requester asks for
        tools; an approver decides on other people's requests.
      </p>
      <pre className="command">make dev-token SUB=mira@halden.example ROLES=requester</pre>
      <pre className="command">make dev-token SUB=lena@halden.example ROLES=approver</pre>
      <form onSubmit={submit} className="stack">
        <label className="field">
          <span>Token</span>
          <textarea
            value={token}
            onChange={(e) => setToken(e.target.value)}
            rows={4}
            spellCheck={false}
            autoComplete="off"
            className="mono"
            required
          />
        </label>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <div>
          <button type="submit" className="primary">
            Sign in
          </button>
        </div>
      </form>
    </section>
  );
}
