import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { DependencyList, ReactNode } from "react";

import { api, forgetInvite, get, messageOf } from "./api";
import type { Me, Track, User } from "./types";

// ---------------------------------------------------------------- loading something

export type Loaded<T> = { data: T | undefined; error: string | undefined; loading: boolean; reload: () => void };

/** Loads something when the screen opens and again when `deps` change. A late answer for old deps is dropped. */
export function useLoad<T>(load: () => Promise<T>, deps: DependencyList): Loaded<T> {
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: true });
  const [round, setRound] = useState(0);
  const loader = useRef(load);
  loader.current = load;

  useEffect(() => {
    let current = true;
    setState((before) => ({ data: before.data, loading: true }));
    loader.current().then(
      (data) => current && setState({ data, loading: false }),
      (error) => current && setState({ error: messageOf(error), loading: false }),
    );
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, round]);

  const reload = useCallback(() => setRound((n) => n + 1), []);
  return { data: state.data, error: state.error, loading: state.loading, reload };
}

// ---------------------------------------------------------------- who is using the app

type SessionValue = {
  user: User | null;
  /** Email is set up on the server: accounts confirm their email, and a forgotten password can be reset. */
  mail: boolean;
  /** False while this account still has its email to confirm. */
  confirmed: boolean;
  error: string | undefined;
  /** The person has changed. `confirmed` is given where the server said it; left out, what was known stands. */
  setUser: (user: User, confirmed?: boolean) => void;
  refresh: () => void;
};

const SessionContext = createContext<SessionValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const loaded = useLoad(() => get<Me>("/api/me"), []);
  const [changed, setChanged] = useState<{ user: User; confirmed?: boolean } | null>(null);
  useEffect(() => setChanged(null), [loaded.data]);
  const setUser = useCallback(
    (user: User, confirmed?: boolean) => setChanged((before) => ({ user, confirmed: confirmed ?? before?.confirmed })),
    [],
  );
  const value = useMemo<SessionValue>(
    () => ({
      user: changed?.user ?? loaded.data?.user ?? null,
      mail: loaded.data?.mail ?? false,
      confirmed: changed?.confirmed ?? loaded.data?.confirmed ?? true,
      error: loaded.error,
      setUser,
      refresh: loaded.reload,
    }),
    [changed, loaded.data, loaded.error, loaded.reload, setUser],
  );
  // An invite is for making an account. Once this device is signed in to one (made here,
  // approved by the admin, or logged in to) the code it came in with has done its work.
  const account = value.user !== null && !value.user.guest;
  useEffect(() => {
    if (account) forgetInvite();
  }, [account]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession needs a SessionProvider above it");
  return value;
}

/** Makes an exam the one the home screen opens on. */
export function useMakeMine() {
  const { setUser } = useSession();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState<string>();
  const makeMine = async (slug: string) => {
    setBusy(slug);
    setError(undefined);
    try {
      const changed = await api<{ user: User }>("PATCH", "/api/me", { track: slug });
      setUser(changed.user);
    } catch (problem) {
      setError(messageOf(problem));
    } finally {
      setBusy(undefined);
    }
  };
  return { makeMine, error, busy };
}

// ---------------------------------------------------------------- the exams

const CatalogContext = createContext<Loaded<{ tracks: Track[] }> | null>(null);

/** The list of exams changes rarely, so it is loaded once for the whole app. */
export function CatalogProvider({ children }: { children: ReactNode }) {
  const loaded = useLoad(() => get<{ tracks: Track[] }>("/api/tracks"), []);
  return <CatalogContext.Provider value={loaded}>{children}</CatalogContext.Provider>;
}

export function useCatalog(): Loaded<{ tracks: Track[] }> {
  const value = useContext(CatalogContext);
  if (!value) throw new Error("useCatalog needs a CatalogProvider above it");
  return value;
}

// ---------------------------------------------------------------- small things

/** Sets the browser tab's title while a screen is open. */
export function useTitle(title: string): void {
  useEffect(() => {
    document.title = title ? `${title}, Exam` : "Exam";
  }, [title]);
}

/** Chromium's offer to install the app, held back so the page can show its own button. */
type InstallOffer = Event & { prompt: () => Promise<void>; userChoice: Promise<unknown> };

export function useInstallPrompt() {
  const [offer, setOffer] = useState<InstallOffer | null>(null);
  useEffect(() => {
    const onOffer = (event: Event) => {
      event.preventDefault();
      setOffer(event as InstallOffer);
    };
    const onInstalled = () => setOffer(null);
    window.addEventListener("beforeinstallprompt", onOffer);
    window.addEventListener("appinstalled", onInstalled);
    return () => {
      window.removeEventListener("beforeinstallprompt", onOffer);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);
  const install = useCallback(async () => {
    if (!offer) return;
    setOffer(null); // an offer can be used once, whatever the answer
    await offer.prompt();
    await offer.userChoice;
  }, [offer]);
  return { canInstall: offer !== null, install };
}
