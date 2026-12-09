import type { Profile } from "./types";

/** The one customer of this demo (same as backend/app/customer.py). There is no login. */
export const CUSTOMER: Profile = {
  name: "Vignesh",
  email: "vignesh@example.com",
  city: "Chennai",
  address: "12 Anna Salai, Teynampet, Chennai 600018",
  avatar: "🧑",
};

export const FIRST_NAME = CUSTOMER.name.split(" ")[0];
