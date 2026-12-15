#!/usr/bin/env python3
"""Build the synthetic minimal COMSOL-like ``.mph`` test fixture.

This fixture is **entirely synthetic**: the XML below is handwritten to
mimic the *structure* COMSOL uses in ``modelinfo.xml`` / ``dmodel.xml``
(component nodes, physics interfaces & features, selections, materials,
mesh, studies, solver sequences, savepoints).  It contains no real model,
no research data and no proprietary COMSOL content beyond generic tag
names.

Regenerate with::

    python tests/fixtures/build_fixture.py            # writes synthetic_model.mph next to this script

The output ZIP is deterministic (fixed timestamps, fixed entry order).
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

FIXTURE_DATE = (2024, 1, 1, 0, 0, 0)

MODELINFO_XML = """<?xml version="1.0" encoding="UTF-8"?>
<modelInfo comsolVersion="6.0.0.318" modelType="MODEL" nodeType="edit" title="" description="" windowTitle="Synthetic Fixture Model" locale="en_US" lastComputationTime="">
  <historyInfo createdIn="COMSOL Multiphysics 6.0 (synthetic fixture)" author="" createdDate="1700000000000" lastModifiedBy="" lastModifiedDate="1700000000000"/>
  <licenseInfo products="CHEM|MICROFLUIDICS"/>
  <physicsInfo physics="Transport_of_Diluted_Species"/>
  <geometryInfo>
    <geom tag="geom1" dimension="3"/>
  </geometryInfo>
</modelInfo>
"""

DMODEL_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Model tag="Model2" name="synthetic_fixture.mph" created="1700000000000" modified="1700000000000">
  <comsolVersion T="0">COMSOL Multiphysics 6.0 (synthetic fixture)</comsolVersion>
  <baseSystem T="0">SI</baseSystem>
  <savedInVersion T="5">1651</savedInVersion>
  <ModelParam tag="param" name="Parameters" created="1700000000000">
    <ModelParamGroupList tag="group" name="Parameters">
      <ModelParamGroup tag="default" name="Parameters 1">
        <ModelParamGroupCaseList tag="paramCase" name="Case 1">
          <param T="33" param="D0" value="1|1,'1e-9[m^2/s]'"/>
          <param T="33" param="c_bulk" value="1|1,'0'"/>
          <param T="33" param="note_placeholder" value="1|1,'test'"/>
        </ModelParamGroupCaseList>
      </ModelParamGroup>
    </ModelParamGroupList>
  </ModelParam>
  <ModelNode tag="comp1" name="Component 1" created="1700000000000">
    <ComponentGeomList tag="geom" name="Geometry list">
      <GeomSequence tag="geom1" name="Geometry 1">
        <GeomFeatureList tag="feature" name="Features">
          <GeomFeature op="Block" tag="blk1" name="Block 1" created="1700000000000">
            <propertyValue T="30" value="0.02" name="depth"/>
            <propertyValue T="30" value="0.02" name="width"/>
            <propertyValue T="30" value="0.005" name="height"/>
          </GeomFeature>
          <GeomFeature op="Cylinder" tag="cyl1" name="Droplet" created="1700000000000">
            <propertyValue T="30" value="0.002" name="r"/>
            <propertyValue T="30" value="0.001" name="h"/>
          </GeomFeature>
        </GeomFeatureList>
      </GeomSequence>
    </ComponentGeomList>
    <ComponentMeshList tag="mesh" name="Mesh list">
      <MeshSequence tag="mesh1" name="Mesh 1">
        <MeshFeatureList tag="feature" name="Features">
          <MeshFeature op="MeshSizeDefault" tag="size" name="Size" created="1700000000000">
            <propertyValue T="30" value="normal" name="predefined"/>
          </MeshFeature>
          <MeshFeature op="FreeTet" tag="ftet1" name="Free Triangular" created="1700000000000"/>
        </MeshFeatureList>
      </MeshSequence>
    </ComponentMeshList>
    <ComponentMaterialList tag="material" name="Materials">
      <Material op="Common" tag="mat1" name="Water" created="1700000000000">
        <selection T="32" selection="LocalSelection" selType="GEOMDIM">
          <explicit dim="3" hDim="3" geom="/geom/geom1" entities="1"/>
        </selection>
        <propertyValue T="30" value="water" name="p:family"/>
      </Material>
    </ComponentMaterialList>
    <ComponentPhysicsList tag="physics" name="Physics">
      <Physics op="TransportOfDilutedSpecies" tag="tds" name="Transport of Diluted Species" created="1700000000000">
        <selection T="32" selection="LocalSelection" flags="16" selType="GEOMDIM">
          <explicit dim="3" hDim="3" geom="/geom/geom1"/>
        </selection>
        <PhysicsFeatureList tag="feature" name="Features">
          <PhysicsFeature op="Fluid" tag="fluid1" name="Fluid 1" created="1700000000000">
            <selection T="32" selection="LocalSelection" flags="16" selType="GEOMDIM">
              <explicit dim="3" hDim="3" geom="/geom/geom1"/>
            </selection>
            <param T="33" param="DF_c1" value="1|1,'userdef'"/>
            <param T="33" param="DF_c1_val" value="9|1,'1e-10[m^2/s]'|1,'0'|1,'0'|1,'0'"/>
            <param T="33" param="DF_c2" value="1|1,'userdef'"/>
            <param T="33" param="DF_c2_val" value="9|1,'1e-9[m^2/s]'|1,'0'|1,'0'|1,'0'"/>
            <param T="33" param="u_src" value="1|1,'userdef'"/>
            <param T="33" param="u" value="3|1,'0'|1,'0'|1,'0'"/>
          </PhysicsFeature>
          <PhysicsFeature op="NoFlux" tag="nflx1" name="No Flux" created="1700000000000">
            <selection T="32" selection="LocalSelection" flags="16" selType="GEOMDIM">
              <explicit dim="2" hDim="2" geom="/geom/geom1" entities="2,3"/>
            </selection>
          </PhysicsFeature>
          <PhysicsFeature op="InitialValue" tag="init1" name="Initial Value 1" created="1700000000000">
            <param T="33" param="c1" value="1|1,'1'"/>
            <param T="33" param="c2" value="1|1,'2'"/>
          </PhysicsFeature>
          <PhysicsFeature op="Continuity" tag="dcont1" name="Continuity 1" created="1700000000000">
            <entityFlags T="51">DISABLED|NODEACTIVATE</entityFlags>
          </PhysicsFeature>
        </PhysicsFeatureList>
      </Physics>
    </ComponentPhysicsList>
  </ModelNode>
  <StudyList tag="study" name="Studies">
    <Study tag="std1" name="Study 1" created="1700000000000">
      <StudyFeatureList tag="feature" name="Features">
        <StudyFeature op="Stationary" tag="stat" name="Stationary" created="1700000000000">
          <entityFlags T="51">DISABLED|NOREMOVE|NODEACTIVATE</entityFlags>
        </StudyFeature>
        <StudyFeature op="Transient" tag="time" name="Time Dependent" created="1700000000000">
          <param T="33" param="trange" value="1|1,'range(0,0.1,1)'"/>
          <param T="33" param="tolist" value="1|1,'range(0,0.1,1)'"/>
        </StudyFeature>
      </StudyFeatureList>
    </Study>
  </StudyList>
  <SolverSequenceList tag="sol" name="Solver sequences">
    <SolverSequence tag="sol1" name="Solution 1" created="1700000000000">
      <SolverFeatureList tag="feature" name="Features">
        <SolverFeature op="StudyStep" tag="st1" name="Study 1 Default Solver" created="1700000000000"/>
        <SolverFeature op="Variables" tag="v1" name="Dependent Variables" created="1700000000000"/>
        <SolverFeature op="TimeStepping" tag="time1" name="Time Stepping" created="1700000000000">
          <propertyValue T="30" value="strict" name="timemarch_method"/>
        </SolverFeature>
        <SolverFeature op="Segregated" tag="seg1" name="Segregated" created="1700000000000"/>
      </SolverFeatureList>
    </SolverSequence>
  </SolverSequenceList>
</Model>
"""

# Decoy savepoint: carries built-in-variable metadata mentioning adsorption
# variables whose features are NOT configured anywhere in dmodel.xml.
SAVEPOINT_XML = """<?xml version="1.0" encoding="UTF-8"?>
<savepoint tag="savepoint1" name="Savepoint 1">
  <!-- Synthetic decoy: built-in variable metadata for a tds interface.
       These names exist in COMSOL's variable catalogue metadata even when
       no adsorption feature is configured; they must NOT be treated as
       evidence of adsorption physics. -->
  <var name="cP_c1" description="concentration at interface, species 1"/>
  <var name="cP_c2" description="concentration at interface, species 2"/>
  <var name="Rads_c1" description="adsorption rate, species 1"/>
  <var name="Rads_c2" description="adsorption rate, species 2"/>
  <var name="KP_c1" description="equilibrium constant (adsorption isotherm)"/>
</savepoint>
"""

ENTRIES = [
    ("modelinfo.xml", MODELINFO_XML),
    ("dmodel.xml", DMODEL_XML),
    ("savepoint1/savepoint.xml", SAVEPOINT_XML),
]


def build(out_path: Path) -> Path:
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in ENTRIES:
            info = zipfile.ZipInfo(name, date_time=FIXTURE_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, text)
    return out_path


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else Path(__file__).parent / "synthetic_model.mph"
    build(out)
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))