import { openSession } from "./session";

const auth = {
  signIn: { email: vi.fn() },
  signUp: { email: vi.fn() },
  emailOtp: { verifyEmail: vi.fn() },
  getSession: vi.fn(),
  token: vi.fn(),
};
vi.mock("@neon/auth", () => ({ createAuthClient: () => auth }));

const session = () => openSession("https://auth.test");
const jwt = (exp: number) => `h.${btoa(JSON.stringify({ exp }))}.s`;

describe("session", () => {
  it("asks for the code when the email is not confirmed yet, and passes other failures on", async () => {
    // the shape the real client throws, seen against a live project
    auth.signIn.email.mockRejectedValueOnce(Object.assign(new Error("Email verification required"), { code: "email_not_confirmed" }));
    expect(await session().signIn("a@b.c", "x")).toBe("verify");
    auth.signIn.email.mockRejectedValueOnce(new Error("Invalid email or password"));
    await expect(session().signIn("a@b.c", "x")).rejects.toThrow("Invalid email or password");
    auth.signIn.email.mockResolvedValueOnce({ data: { user: {} }, error: null });
    expect(await session().signIn("a@b.c", "x")).toBe("in");
  });

  it("treats a new account without a token as not signed in", async () => {
    auth.signUp.email.mockResolvedValueOnce({ data: { token: null, user: {} }, error: null });
    expect(await session().signUp("a@b.c", "x")).toBe("verify");
  });

  it("says whether confirming the email also signed the person in", async () => {
    auth.emailOtp.verifyEmail.mockResolvedValue({ data: {}, error: null });
    auth.getSession.mockResolvedValueOnce({ data: { user: { email: "a@b.c" } } }).mockResolvedValueOnce({ data: null });
    expect(await session().confirm("a@b.c", "1")).toBe(true);
    expect(await session().confirm("a@b.c", "1")).toBe(false);
  });

  it("reuses a token until shortly before it expires", async () => {
    const now = Math.floor(Date.now() / 1000);
    auth.token.mockResolvedValueOnce({ data: { token: jwt(now + 30) } }).mockResolvedValueOnce({ data: { token: jwt(now + 900) } });
    const s = session();
    await s.token();
    const second = await s.token();
    expect(await s.token()).toBe(second);
    expect(auth.token).toHaveBeenCalledTimes(2);
  });
});
