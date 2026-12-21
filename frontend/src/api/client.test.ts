import { ApiClient, ApiError } from "./client";
import { jsonResponse } from "@/test/utils";

describe("ApiClient", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("refreshes once on 401 and retries with the new token", async () => {
    const client = new ApiClient();
    client.setToken("old");
    const seen: (string | null)[] = [];
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      seen.push(new Headers(init?.headers).get("Authorization"));
      if (url.endsWith("/auth/refresh"))
        return Promise.resolve(
          jsonResponse({
            access_token: "new",
            token_type: "bearer",
            expires_in: 900,
            refresh_token: "r",
          }),
        );
      if (
        url.endsWith("/clips") &&
        new Headers(init?.headers).get("Authorization") === "Bearer old"
      )
        return Promise.resolve(jsonResponse({ status: 401, title: "Unauthorized" }, 401));
      return Promise.resolve(jsonResponse({ items: [], next_cursor: null }));
    });
    const res = await client.get<{ items: unknown[] }>("/clips");
    expect(res.items).toEqual([]);
    expect(client.accessToken).toBe("new");
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(seen.at(-1)).toBe("Bearer new");
  });

  it("turns problem+json into ApiError", async () => {
    const client = new ApiClient();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse(
        { type: "/problems/conflict", title: "Conflict", status: 409, detail: "dup" },
        409,
      ),
    );
    await expect(client.post("/cards", {})).rejects.toMatchObject({
      status: 409,
      message: "dup",
    });
    await expect(client.post("/cards", {})).rejects.toBeInstanceOf(ApiError);
  });
});
