"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { FullPageLoader } from "@/components/brand";

/**
 * A moved route.
 *
 * The sections were reorganised, but old links — bookmarks, a URL in an
 * email, a browser's address-bar history — have to keep working. Each old
 * path stays as a route and forwards to where its content now lives, with
 * any filter the old page implied carried across in the query string.
 */
export function Redirect({ to, message }: { to: string; message: string }) {
  const router = useRouter();

  useEffect(() => {
    router.replace(to);
  }, [router, to]);

  return <FullPageLoader message={message} />;
}
