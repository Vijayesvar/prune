import Link from "next/link";
import { revalidatePath } from "next/cache";
import { api } from "@/lib/api";
import type { Brand, Me } from "@/lib/types";
import { Button, Card, Input, Notice, PageTitle } from "@/components/ui";

const MAX_LOGO = 350_000;

async function saveBrand(form: FormData) {
  "use server";
  let logo: string | null = String(form.get("current_logo") || "") || null;
  const file = form.get("logo");
  if (file instanceof File && file.size > 0) {
    if (file.size > MAX_LOGO || !file.type.startsWith("image/")) throw new Error("Logo must be an image under 350 KB.");
    logo = `data:${file.type};base64,${Buffer.from(await file.arrayBuffer()).toString("base64")}`;
  }
  await api("/v1/brand", {
    method: "PUT",
    body: JSON.stringify({
      agency_name: String(form.get("agency_name") || "") || null,
      client_name: String(form.get("client_name") || "") || null,
      primary_color: String(form.get("primary_color") || "") || null,
      logo_data_uri: logo,
    }),
  });
  revalidatePath("/settings/brand");
}

export default async function BrandPage() {
  const me = await api<Me>("/v1/me");
  if (!me.plan.branded_pdf) {
    return (
      <>
        <PageTitle>Brand</PageTitle>
        <Notice>
          White-label PDF reports are part of Agency. <Link className="underline" href="/settings/billing">Upgrade</Link>.
        </Notice>
      </>
    );
  }
  const brand = await api<Brand>("/v1/brand");
  return (
    <>
      <PageTitle sub="Used on PDF reports you hand to clients.">Brand</PageTitle>
      <Card className="max-w-lg">
        <form action={saveBrand} className="space-y-3">
          <Input label="Agency name" name="agency_name" defaultValue={brand.agency_name ?? ""} />
          <Input label="Default client name" name="client_name" defaultValue={brand.client_name ?? ""} />
          <Input label="Primary colour" name="primary_color" type="text" pattern="#[0-9a-fA-F]{3,8}"
            placeholder="#2f6f4f" defaultValue={brand.primary_color ?? ""} />
          <input type="hidden" name="current_logo" value={brand.logo_data_uri ?? ""} />
          <Input label="Logo (PNG or SVG, under 350 KB)" name="logo" type="file" accept="image/png,image/svg+xml,image/jpeg" />
          {brand.logo_data_uri && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={brand.logo_data_uri} alt="Current logo" className="h-12" />
          )}
          <Button type="submit" disabled={me.role === "member"}>
            Save
          </Button>
        </form>
      </Card>
    </>
  );
}
