import { describe, it, expect } from 'vitest'
import { OVH_S3_REGIONS, regionLocation } from './sovereignty'
import { SITES } from '../style/FranceMap'

describe('régions OVHcloud', () => {
  it.each([
    ['gra', 'Gravelines'], ['SBG', 'Strasbourg'], ['rbx', 'Roubaix'],
    ['eu-west-par', 'Paris'], ['EU-WEST-PAR', 'Paris'], ['GRA11', 'Gravelines'],
  ])('%s se trouve à %s', (code, city) => {
    expect(regionLocation(code)).toMatchObject({ city, country: 'France' })
  })

  // « eu-south-mil » (Milan) commence comme Paris.
  it.each(['eu-south-mil', 'waw', '', undefined])('%s ne reçoit pas de ville au hasard', (code) => {
    expect(regionLocation(code).city).toBeNull()
  })

  it('le code de chaque région est celui de son adresse S3', () => {
    for (const [code, { endpoint }] of Object.entries(OVH_S3_REGIONS)) {
      expect(endpoint).toBe(`https://s3.${code}.io.cloud.ovh.net`)
    }
  })

  it('chaque région proposée est placée sur la carte', () => {
    expect(Object.keys(SITES).sort()).toEqual(Object.keys(OVH_S3_REGIONS).sort())
  })
})
