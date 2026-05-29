/**
 * app/page.tsx — Root Page (/)
 *
 * Redirects to /login. In a production app you might have
 * a landing page here, but for now the entry point is login.
 */
import { redirect } from "next/navigation";

export default function HomePage() {
  redirect("/login");
}
