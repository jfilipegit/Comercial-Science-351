export interface TaxIncentiveRule {
  country: string;
  countryName: string;
  label: string;
  rate: number;
  hasLocalAccreditation: boolean;
}

export const TAX_INCENTIVE_RULES: Record<string, TaxIncentiveRule> = {
  PT: {
    country: 'PT',
    countryName: 'Portugal',
    label: 'SIFIDE II (até 82,5% ANI)',
    rate: 0.825,
    hasLocalAccreditation: true,
  },
  ES: {
    country: 'ES',
    countryName: 'Espanha',
    label: 'Deducciones I+D+i — Art. 35 LIS (25%–42%)',
    rate: 0.335,
    hasLocalAccreditation: false,
  },
  FR: {
    country: 'FR',
    countryName: 'França',
    label: "Crédit d'Impôt Recherche — CIR (30%)",
    rate: 0.30,
    hasLocalAccreditation: false,
  },
  DE: {
    country: 'DE',
    countryName: 'Alemanha',
    label: 'Forschungszulage — FZulG (25%)',
    rate: 0.25,
    hasLocalAccreditation: false,
  },
  NL: {
    country: 'NL',
    countryName: 'Países Baixos',
    label: 'WBSO R&D Credit (32%)',
    rate: 0.32,
    hasLocalAccreditation: false,
  },
  IT: {
    country: 'IT',
    countryName: 'Itália',
    label: "Credito d'Imposta R&S (20%)",
    rate: 0.20,
    hasLocalAccreditation: false,
  },
  US: {
    country: 'US',
    countryName: 'Estados Unidos',
    label: 'Federal R&D Credit — IRC Sec. 41 (20%)',
    rate: 0.20,
    hasLocalAccreditation: false,
  },
  BR: {
    country: 'BR',
    countryName: 'Brasil',
    label: 'Lei do Bem — Lei 11.196/05 (20,4%)',
    rate: 0.204,
    hasLocalAccreditation: false,
  },
  CH: {
    country: 'CH',
    countryName: 'Suíça',
    label: 'Enquadramento Bilateral CH (Innosuisse + ANI / Eurostars · Sem dedução Art. 25a STAF em I&D executado em PT)',
    rate: 0.0,
    hasLocalAccreditation: false,
  },
  SG: {
    country: 'SG',
    countryName: 'Singapura',
    label: 'Enterprise Innovation Scheme — EIS (25%)',
    rate: 0.25,
    hasLocalAccreditation: false,
  },
  BE: {
    country: 'BE',
    countryName: 'Bélgica',
    label: 'R&D Tax Credit / Innovation Income Deduction (20,5%)',
    rate: 0.205,
    hasLocalAccreditation: false,
  },
  LU: {
    country: 'LU',
    countryName: 'Luxemburgo',
    label: 'IP Box & R&D Investment Tax Credit (18%)',
    rate: 0.18,
    hasLocalAccreditation: false,
  },
  DK: {
    country: 'DK',
    countryName: 'Dinamarca',
    label: 'Ligningsloven § 8 B — R&D Super-Deduction (22%)',
    rate: 0.22,
    hasLocalAccreditation: false,
  },
  AE: {
    country: 'AE',
    countryName: 'Emirados Árabes Unidos',
    label: 'UAE Corporate Tax R&D Incentive (15%)',
    rate: 0.15,
    hasLocalAccreditation: false,
  },
  SA: {
    country: 'SA',
    countryName: 'Arábia Saudita',
    label: 'RDIA / ZATCA R&D Tax & Grant Incentive (15%)',
    rate: 0.15,
    hasLocalAccreditation: false,
  },
  TW: {
    country: 'TW',
    countryName: 'Taiwan',
    label: 'Statute for Industrial Innovation — Art. 10 (15%)',
    rate: 0.15,
    hasLocalAccreditation: false,
  },
  JP: {
    country: 'JP',
    countryName: 'Japão',
    label: 'R&D Tax Credit — Special Taxation Measures Act (14%)',
    rate: 0.14,
    hasLocalAccreditation: false,
  },
  UK: {
    country: 'UK',
    countryName: 'Reino Unido',
    label: 'RDEC / Merged R&D Expenditure Credit (20%)',
    rate: 0.20,
    hasLocalAccreditation: false,
  },
};

export const GLOBAL_TAX_INCENTIVE_LABEL =
  'Incentivos fiscais I&D consolidados (multi-país)';

export function getTaxIncentiveRule(countryCode?: string): TaxIncentiveRule {
  const iso = (countryCode || '').trim().toUpperCase();
  if (iso && TAX_INCENTIVE_RULES[iso]) {
    return TAX_INCENTIVE_RULES[iso];
  }
  return {
    country: iso || 'GLOBAL',
    countryName: iso || 'Global',
    label: GLOBAL_TAX_INCENTIVE_LABEL,
    rate: 0.20,
    hasLocalAccreditation: false,
  };
}
