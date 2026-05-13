/**
 * components/Navbar.tsx — Persistent Navigation Bar
 *
 * "use client" because it needs:
 * - supabase.auth.signOut() (browser-side)
 * - supabase.auth.getUser() to show the display name
 * - useRouter for redirect after signout
 *
 * This appears on every authenticated page via the (app) layout.
 */
"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { createClient } from "@/lib/supabase";

export default function Navbar() {
  const supabase = createClient();
  const router = useRouter();
  const [displayName, setDisplayName] = useState("");

  useEffect(() => {
    async function loadUser() {
      const { data: { user } } = await supabase.auth.getUser();
      if (user) {
        setDisplayName(
          user.user_metadata?.display_name || user.email || "User"
        );
      }
    }
    loadUser();
  }, [supabase]);

  async function handleSignOut() {
    await supabase.auth.signOut();
    router.push("/login");
  }

  return (
    <nav className="bg-white border-b border-slate-200 sticky top-0 z-50">
      <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-16">
          {/* Left: Logo + Book Title */}
          <Link href="/dashboard" className="flex items-center gap-3">
            <div className="w-8 h-8 bg-teal-600 rounded-lg flex items-center justify-center">
              <span className="text-white font-bold text-sm">DQ</span>
            </div>
            <div>
              <span className="font-semibold text-slate-900 text-sm">
                DentalQuest
              </span>
              <span className="hidden sm:inline text-slate-400 text-xs ml-2">
                Maxillofacial Radiology
              </span>
            </div>
          </Link>

          {/* Right: User info + actions */}
          <div className="flex items-center gap-4">
            <span className="text-sm text-slate-600 hidden sm:inline">
              {displayName}
            </span>
            <Link
              href="/profile"
              className="text-sm text-slate-500 hover:text-teal-600 transition"
            >
              Profile
            </Link>
            <button
              onClick={handleSignOut}
              className="text-sm text-slate-500 hover:text-red-600 transition"
            >
              Sign Out
            </button>
          </div>
        </div>
      </div>
    </nav>
  );
}
