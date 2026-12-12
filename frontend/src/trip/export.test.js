import { describe, expect, it } from "vitest";
import { googleMapsDayUrl, googleMapsPlaceUrl, keepsakeFileName, placeQuery, sketchMap } from "./export.js";

const stop = (id, lat, lng) => ({ id, name: id, lat, lng });

describe("Google Maps link for a day", () => {
  it("origin, waypoints, destination and the day's travel mode", () => {
    const day = { travel_mode: "transit", stops: [stop("a", 35.1, 139.1), stop("b", 35.2, 139.2), stop("c", 35.3, 139.3)] };
    const { url, truncated } = googleMapsDayUrl(day);
    const params = new URL(url).searchParams;
    expect(url).toMatch(/^https:\/\/www\.google\.com\/maps\/dir\/\?/);
    expect(params.get("origin")).toBe("35.1,139.1");
    expect(params.get("waypoints")).toBe("35.2,139.2");
    expect(params.get("destination")).toBe("35.3,139.3");
    expect(params.get("travelmode")).toBe("transit");
    expect(truncated).toBe(false);
  });

  it("starts and ends at the stay, skips places without a position, caps waypoints at 9", () => {
    const hotel = { id: "h", name: "Hotel", lat: 1, lng: 1, check_in: "2027-04-01", check_out: "2027-04-05", bookends: true };
    const stops = [stop("x", null, null), ...Array.from({ length: 11 }, (_, i) => stop(`s${i}`, 2 + i, 2))];
    const { url, truncated } = googleMapsDayUrl({ date: "2027-04-02", stops }, [hotel]);
    const params = new URL(url).searchParams;
    expect(params.get("origin")).toBe("1,1");
    expect(params.get("destination")).toBe("1,1");
    expect(params.get("waypoints").split("|")).toHaveLength(9);
    expect(params.get("travelmode")).toBe("walking");
    expect(truncated).toBe(true);
  });

  it("one place is a search, none is no link", () => {
    expect(googleMapsDayUrl({ stops: [stop("a", 1, 2)] }).url).toBe("https://www.google.com/maps/search/a/@1,2,17z");
    expect(googleMapsDayUrl({ stops: [] })).toBeNull();
  });
});

describe("keepsake helpers", () => {
  it("draws the trip inside the box, keeping its shape", () => {
    const days = [{ stops: [stop("a", 35, 139), stop("b", 36, 140)] }];
    const map = sketchMap(days, []);
    for (const [x, y] of map.pins[0]) {
      expect(x).toBeGreaterThanOrEqual(0);
      expect(x).toBeLessThanOrEqual(640);
      expect(y).toBeGreaterThanOrEqual(0);
      expect(y).toBeLessThanOrEqual(360);
    }
    // North is up: the northern stop (b) is higher on the page.
    expect(map.pins[0][1][1]).toBeLessThan(map.pins[0][0][1]);
    expect(sketchMap([{ stops: [] }], [])).toBeNull();
  });

  it("makes a safe file name", () => {
    expect(keepsakeFileName('Tokyo: "spring" / 2027')).toBe("Tokyo spring 2027.html");
    expect(keepsakeFileName("")).toBe("Trip.html");
  });
});

describe("finding the place in Google Maps, not just its coordinates", () => {
  const wawel = { name: "Wawel Castle", address: "Wawel 5, Kraków", lat: 50.054, lng: 19.935 };

  it("uses the name and address", () => {
    expect(placeQuery(wawel)).toBe("Wawel Castle, Wawel 5, Kraków");
    expect(placeQuery({ ...wawel, address: "Wawel Castle, Kraków" })).toBe("Wawel Castle, Kraków"); // no doubling
    expect(googleMapsPlaceUrl(wawel)).toBe(
      "https://www.google.com/maps/search/?api=1&query=Wawel%20Castle%2C%20Wawel%205%2C%20Krak%C3%B3w",
    );
  });

  it("searches the name around the spot when there's no address", () => {
    expect(googleMapsPlaceUrl({ name: "Pontocho Alley", lat: 35.0045, lng: 135.7709 })).toBe(
      "https://www.google.com/maps/search/Pontocho%20Alley/@35.0045,135.7709,17z",
    );
    expect(placeQuery({ name: "Pontocho Alley", lat: 35.0045, lng: 135.7709 })).toBe("35.0045,135.7709");
  });

  it("keeps coordinates for the AI's placeholder stays", () => {
    const stay = { name: "Krakow: central area (choose a hotel)", address: "Krakow", lat: 50.06, lng: 19.94 };
    expect(placeQuery(stay)).toBe("50.06,19.94");
    expect(googleMapsPlaceUrl(stay)).toBe("https://www.google.com/maps/search/?api=1&query=50.06%2C19.94");
  });

  it("names the places in a day's directions", () => {
    const day = { stops: [wawel, { name: "Kazimierz", lat: 50.05, lng: 19.94 }] };
    const params = new URL(googleMapsDayUrl(day).url).searchParams;
    expect(params.get("origin")).toBe("Wawel Castle, Wawel 5, Kraków");
    expect(params.get("destination")).toBe("50.05,19.94");
  });
});

describe("sketchMap's area, for a real map behind it", () => {
  it("covers the pins, with the box's shape", () => {
    const day = { stops: [{ id: "a", lat: 50.05, lng: 19.93 }, { id: "b", lat: 50.07, lng: 19.95 }] };
    const map = sketchMap([day], []);
    const [[west, south], [east, north]] = map.bounds;
    expect(west).toBeLessThan(19.93);
    expect(east).toBeGreaterThan(19.95);
    expect(south).toBeLessThan(50.05);
    expect(north).toBeGreaterThan(50.07);
    // Pins land where those degrees are in the box (same projection both ways).
    const [x, y] = map.pins[0][0];
    expect(Math.abs(x - ((19.93 - west) / (east - west)) * map.width)).toBeLessThan(1);
    expect(y).toBeGreaterThan(0);
  });
});
