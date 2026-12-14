import { useEffect } from "react";
import { BrowserRouter, Link, Route, Routes, useLocation } from "react-router-dom";

import { Backdrop } from "./components/Backdrop";
import { Shell } from "./components/Shell";
import { Empty } from "./components/States";
import { CatalogProvider, SessionProvider } from "./lib/hooks";
import { Account } from "./pages/Account";
import { Admin } from "./pages/Admin";
import { Cards } from "./pages/Cards";
import { ClassPage } from "./pages/Class";
import { ExamPage, Exams, Home } from "./pages/Exam";
import { Paid } from "./pages/Paid";
import { Practice } from "./pages/Practice";
import { Progress } from "./pages/Progress";
import { Saved } from "./pages/Saved";
import { AttemptPage, ResultPage, TestIntro } from "./pages/Test";

/** A new screen starts at its top, as a new page would. */
function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0); // in newer browsers this returns a promise, which an effect must not return
  }, [pathname]);
  return null;
}

function NotFound() {
  return (
    <Empty title="There is nothing at this address." action={<Link className="btn" to="/">Go home</Link>}>
      The link may be old, or mistyped.
    </Empty>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <ScrollToTop />
      <Backdrop />
      <SessionProvider>
        <CatalogProvider>
          <Routes>
            <Route element={<Shell />}>
              <Route index element={<Home />} />
              <Route path="exams" element={<Exams />} />
              <Route path="exam/:track" element={<ExamPage />} />
              <Route path="test/:slug" element={<TestIntro />} />
              <Route path="result/:id" element={<ResultPage />} />
              <Route path="progress" element={<Progress />} />
              <Route path="saved" element={<Saved />} />
              <Route path="account" element={<Account />} />
              <Route path="account/class/:id" element={<ClassPage />} />
              <Route path="paid" element={<Paid />} />
              <Route path="admin" element={<Admin />} />
              <Route path="*" element={<NotFound />} />
            </Route>
            {/* Focused screens: no frame, so nothing competes with the question. */}
            <Route path="practice/:track" element={<Practice />} />
            <Route path="cards/:track/:subject" element={<Cards />} />
            <Route path="attempt/:id" element={<AttemptPage />} />
          </Routes>
        </CatalogProvider>
      </SessionProvider>
    </BrowserRouter>
  );
}
