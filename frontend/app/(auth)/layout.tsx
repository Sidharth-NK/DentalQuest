/**
 * app/(auth)/layout.tsx — Auth Layout
 *
 * This layout wraps ONLY the login and signup pages.
 * It centers everything on screen with a clean background.
 * No navbar here — the user isn't logged in yet.
 *
 * ROUTE GROUPS:
 * The (auth) folder name with parentheses means "group these pages
 * together for layout purposes, but don't add 'auth' to the URL."
 * So /login works, not /auth/login.
 */
export default function AuthLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="w-full max-w-md animate-fade-in">
        {children}
      </div>
    </div>
  );
}
