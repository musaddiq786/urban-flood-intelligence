import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";
import ProtectedRoute from "../auth/ProtectedRoute";
import LoginPage from "../pages/LoginPage";
import { errorResponse, makeUser, mockApi, renderApp, sessionRoutes } from "./utils";

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function Routed({ minimum }: { minimum?: "VIEWER" | "OPERATOR" | "ADMIN" }) {
  return (
    <>
      <Where />
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route
          path="/secret"
          element={
            <ProtectedRoute minimum={minimum}>
              <p>secret content</p>
            </ProtectedRoute>
          }
        />
        <Route path="/" element={<p>home content</p>} />
      </Routes>
    </>
  );
}

describe("login page", () => {
  it("signs in and goes to the page the user asked for", async () => {
    const user = makeUser("OPERATOR");
    const { calls } = mockApi({
      "POST /auth/login": () => ({ access_token: "a", refresh_token: "r", token_type: "bearer", expires_in: 900, user }),
    });
    renderApp(<Routed />, { route: "/secret" });
    expect(await screen.findByRole("heading", { name: "Urban Flood Intelligence" })).toBeInTheDocument();
    expect(screen.getByTestId("where")).toHaveTextContent("/login");

    await userEvent.type(screen.getByLabelText("Email"), "op@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "correct-horse-battery");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("secret content")).toBeInTheDocument();
    expect(calls[0]).toMatchObject({ method: "POST", path: "/auth/login", body: { email: "op@example.com", password: "correct-horse-battery" } });
    expect(localStorage.getItem("ufi.refresh")).toBe("r");
  });

  it("disables the button until both fields are filled", async () => {
    mockApi({});
    renderApp(<LoginPage />, { route: "/login" });
    const button = await screen.findByRole("button", { name: "Sign in" });
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Email"), "a@example.com");
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Password"), "x");
    expect(button).toBeEnabled();
  });

  it.each([
    [401, "INVALID_CREDENTIALS", "Incorrect email or password."],
    [429, "RATE_LIMITED", "Too many attempts. Please wait a minute and try again."],
    [500, "INTERNAL_ERROR", "Sign in failed. Please try again."],
  ])("shows a plain message for HTTP %i", async (status, code, message) => {
    mockApi({ "POST /auth/login": () => errorResponse(status, code, "server text that must not leak") });
    renderApp(<LoginPage />, { route: "/login" });
    await userEvent.type(await screen.findByLabelText("Email"), "a@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(screen.queryByText(/must not leak/)).toBeNull();
  });

  it("shows a network message when the server is unreachable", async () => {
    globalThis.fetch = (() => Promise.reject(new TypeError("down"))) as typeof fetch;
    renderApp(<LoginPage />, { route: "/login" });
    await userEvent.type(await screen.findByLabelText("Email"), "a@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the server");
  });

  it("is available in Marathi", async () => {
    mockApi({});
    renderApp(<LoginPage />, { route: "/login" });
    await userEvent.selectOptions(await screen.findByLabelText("Language"), "mr");
    expect(await screen.findByRole("button", { name: "साइन इन करा" })).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("mr");
    expect(localStorage.getItem("ufi.language")).toBe("mr");
  });
});

describe("protected routes", () => {
  it("sends signed-out visitors to the login page", async () => {
    renderApp(<Routed />, { route: "/secret" });
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/login"));
    expect(screen.queryByText("secret content")).toBeNull();
  });

  it("restores a stored session after a page reload", async () => {
    mockApi(sessionRoutes("VIEWER"));
    renderApp(<Routed />, { route: "/secret" });
    expect(await screen.findByText("secret content")).toBeInTheDocument();
    expect(screen.getByTestId("where")).toHaveTextContent("/secret");
  });

  it("sends the user to login when the stored session is dead", async () => {
    localStorage.setItem("ufi.refresh", "revoked");
    mockApi({ "POST /auth/refresh": () => errorResponse(401, "INVALID_TOKEN", "no") });
    renderApp(<Routed />, { route: "/secret" });
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/login"));
    expect(localStorage.getItem("ufi.refresh")).toBeNull();
  });

  it("keeps the saved session and offers a retry when the server does not answer", async () => {
    localStorage.setItem("ufi.refresh", "stored-refresh");
    const user = makeUser("VIEWER");
    let serverUp = false;
    mockApi({
      "POST /auth/refresh": () =>
        serverUp
          ? { access_token: "a", refresh_token: "r2", token_type: "bearer", expires_in: 900, user }
          : new Response("Bad Gateway", { status: 502 }),
      "GET /auth/me": () => user,
    });
    renderApp(<Routed />, { route: "/secret" });
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the server");
    expect(screen.getByTestId("where")).toHaveTextContent("/secret"); // NOT sent to the login page
    expect(localStorage.getItem("ufi.refresh")).toBe("stored-refresh"); // still signed in

    serverUp = true;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("secret content")).toBeInTheDocument();
  });

  it("tells a user with too low a role what is needed", async () => {
    mockApi(sessionRoutes("VIEWER"));
    renderApp(<Routed minimum="ADMIN" />, { route: "/secret" });
    expect(await screen.findByRole("alert")).toHaveTextContent("You need the Admin role");
    expect(screen.queryByText("secret content")).toBeNull();
  });

  it("lets a higher role through", async () => {
    mockApi(sessionRoutes("ADMIN"));
    renderApp(<Routed minimum="OPERATOR" />, { route: "/secret" });
    expect(await screen.findByText("secret content")).toBeInTheDocument();
  });
});
