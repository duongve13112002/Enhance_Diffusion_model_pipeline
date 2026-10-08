"""Artifact-bound architecture and licence identities (PM manifests, 2026-10-08)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DinoIdentity:
    family: str
    variant: str
    repository: str
    revision: str
    dimensions: int
    layers: int
    heads: int
    patch_size: int
    registers: int
    gated: bool
    manifest_sha256: str
    licence_name: str
    licence_source: str


# Immutable approved artifact identity; these are not deployment defaults.
_PINS = (
    (
        "dinov2",
        "small",
        "ed25f3a31f01632728cabb09d1542f84ab7b0056",
        384,
        12,
        6,
        "c3f3fa054b2f5f2cd2c4ff87c94e2f43627b7dbef86926daf68f5f500c1e2f3d",
    ),
    (
        "dinov2",
        "base",
        "f9e44c814b77203eaa57a6bdbbd535f21ede1415",
        768,
        12,
        12,
        "52bf6b81958caebdd36dc801edea639f32e3a3495988bcfaeb65f2120331d99a",
    ),
    (
        "dinov2",
        "large",
        "47b73eefe95e8d44ec3623f8890bd894b6ea2d6c",
        1024,
        24,
        16,
        "8f4d5ce8c5f5bea324eb1092444b290cab69b3331ec739029fd2b325084155ce",
    ),
    (
        "dinov2",
        "giant",
        "611a9d42f2335e0f921f1e313ad3c1b7178d206d",
        1536,
        40,
        24,
        "583762b72c1b787dd5bfd5a3297131735583e8ccb1fa6ff1a05ba3b637aacc89",
    ),
    (
        "dinov3",
        "vits16",
        "114c1379950215c8b35dfcd4e90a5c251dde0d32",
        384,
        12,
        6,
        "c6eb107f32a28603d24bcc5c7b15312baaaf1e99f97835a8894d8f2e42321395",
    ),
    (
        "dinov3",
        "vits16plus",
        "c93d816fc9e567563bc068f01475bec89cc634a6",
        384,
        12,
        6,
        "6ca94bcf35f72bc9adfe3abb2e1a24b3e4cdcf58fbcda832c37490ccbb93d82f",
    ),
    (
        "dinov3",
        "vitb16",
        "5931719e67bbdb9737e363e781fb0c67687896bc",
        768,
        12,
        12,
        "92091081f2995cd7fbd2c717130857efa08d92ae774b1ca11a43d1f972e4e60d",
    ),
    (
        "dinov3",
        "vitl16",
        "ea8dc2863c51be0a264bab82070e3e8836b02d51",
        1024,
        24,
        16,
        "94f280217f4baee86fdb8b13bed4023254c7d3baa6cdfe1318f992a813272f90",
    ),
)


def approved_dino_identity(family: str, variant: str) -> DinoIdentity:
    for fam, var, revision, dimensions, layers, heads, digest in _PINS:
        if (fam, var) == (family, variant):
            v3 = fam == "dinov3"
            repository = f"facebook/{fam}-{var}" + ("-pretrain-lvd1689m" if v3 else "")
            return DinoIdentity(
                fam,
                var,
                repository,
                revision,
                dimensions,
                layers,
                heads,
                16 if v3 else 14,
                4 if v3 else 0,
                var in {"giant", "vits16plus"},
                digest,
                "DINOv3 License" if v3 else "Apache-2.0",
                f"https://huggingface.co/{repository}/blob/{revision}/LICENSE",
            )
    raise ValueError("unsupported DINO family/variant")
