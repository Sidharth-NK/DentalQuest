/**
 * app/(app)/layout.tsx — Authenticated App Layout
 *
 * This layout wraps ALL pages that require the user to be logged in:
 * dashboard, chapter, quiz, results, profile.
 *
 * It includes the Navbar at the top and checks for authentication.
 * If the user is not logged in, they get redirected to /login.
 *
 * WHY "use client"?
 * We need to check supabase.auth.getUser() in the browser to decide
 * whether to show the page or redirect. This requires client-side JS.
 */
"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { createClient } from "@/lib/supabase";
import Navbar from "@/components/Navbar";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const supabase = createClient();
  const router = useRouter();
  const [loading, setLoading] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);

  useEffect(() => {
    async function checkAuth() {
      const { data: { user } } = await supabase.auth.getUser();
      if (!user) {
        router.push("/login");
      } else {
        setAuthenticated(true);
      }
      setLoading(false);
    }
    checkAuth();
  }, [supabase, router]);

  // Show nothing while checking auth (prevents flash of content)
  if (loading) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center">
        <div className="w-8 h-8 border-2 border-teal-600 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!authenticated) return null;

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar />
      <main className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        {children}
      </main>
    </div>
  );
}
