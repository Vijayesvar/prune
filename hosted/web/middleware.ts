export { default } from "next-auth/middleware";

export const config = {
  matcher: ["/workflows/:path*", "/audits/:path*", "/diff/:path*", "/alerts/:path*", "/settings/:path*", "/onboarding"],
};
