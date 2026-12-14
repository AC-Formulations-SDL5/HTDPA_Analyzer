<p align="center">
  <img src="media/logo.png" alt="Self-Driving Laboratory, Acceleration Consortium, University of Toronto" width="420">
</p>

<p align="center">
  <img src="media/HTDA_Demo_2.gif" alt="HTDA demonstration" width="100%">
</p>

**[Open the full-resolution HTDA demonstration video](media/HTDA_demo.mp4)**

# HTDPA Analyzer

**Self-Driving Laboratory (SDL5) Formulation**  
**Acceleration Consortium - University of Toronto**

This repository contains the data, software, device designs, laboratory automation, and computational analyses supporting a scientific manuscript submitted to *Digital Discovery*. It is organized as a data-availability and reproducibility package for the high-throughput diffusion/permeation apparatus (HTDPA) and its self-driving laboratory workflow.

## Repository map

| Path | Contents |
| --- | --- |
| [`Example_data/`](Example_data/) | Raw example release datasets in Excel format for formulation and probe conditions. |
| [`Programming/OT_Protocol/`](Programming/OT_Protocol/) | Opentrons protocol used for automated sampling, media replacement, and lid handling. |
| [`Programming/OT_LabWare/`](Programming/OT_LabWare/) | Custom labware definitions used by the OT-2 workflow. |
| [`HTDA_Control_Platform/`](HTDA_Control_Platform/) | Revision: one lab-PC dashboard that runs the bench camera livestream, OT-2 protocol planning and control, the Epoch 2 plate reader, and the RMSP V6 syringe pump with live flow and temperature monitoring. |
| [`CAD_files/`](CAD_files/) | STL geometry for the HTDPA cell, reciprocating pump, holders, and related components. |
| [`UI/`](UI/) | Streamlit dashboard for release-profile QC, kinetic fitting, and manuscript summary figures. |
| [`HTDPA_RMSP_Files/`](HTDPA_RMSP_Files/) | RMSP Figure 2 and Figure S2 analyses, source data, generated figures, and post-equilibration validation workflow. |
| [`HTDA_Cell_CFD_Sim/`](HTDA_Cell_CFD_Sim/) | Transient Warp simulation, vorticity sweep, post-processing, notebook, and Ansys Workbench/Fluent files. |
| [`media/`](media/) | Repository presentation assets: quality-optimized and source GIFs, full-resolution video, and SDL5/Acceleration Consortium logo. |

## Reproducibility workflow

The repository is intended to preserve the path from physical design and automated experimentation to analysis and simulation:

1. **Device design:** Inspect the STL files in `CAD_files/` and the CFD/Workbench project in `HTDA_Cell_CFD_Sim/Workbench/`.
2. **Automated experiment:** Review the protocol and labware definitions in `Programming/` before loading a protocol onto an Opentrons system. The revised workflow runs the experiment from the dashboard in `HTDA_Control_Platform/`, which plans and runs the OT-2 protocol, drives the pump, reads the plate and streams the bench camera.
3. **Raw data:** Use the workbooks in `Example_data/` as the input data for release analysis. Preserve the original files when creating derived outputs.
4. **Analysis:** Run the dashboard in `UI/` to inspect release profiles, assay QC, kinetic models, apparent permeability, and the Korsmeyer-Peppas exponent.
5. **Flow simulation:** Follow [`HTDA_Cell_CFD_Sim/README.md`](HTDA_Cell_CFD_Sim/README.md) to reproduce the transient and steady-state design-supporting calculations.

## Release-analysis dashboard

The dashboard applies the publication-matched analysis rules documented in [`UI/README_HTDPA_dashboard.md`](UI/README_HTDPA_dashboard.md), including:

- strict-majority LOQ validation for quantitative time points;
- exclusion of negative cumulative-release values;
- common analysis windows for Zero-order, Higuchi, and First-order fits;
- optional start/end control for Korsmeyer-Peppas and Peppas-Sahlin fits;
- replicate-based CV reporting;
- six-panel summary output for release, variability, linearity, model fit, apparent `Kp`, and apparent `n`.

Install the dashboard dependencies and launch it from the dashboard directory:

```powershell
cd UI
python -m pip install -r requirements_htdpa_dashboard.txt
streamlit run htdpa_release_dashboard.py
```

The dashboard accepts the example Excel workbooks and can export analysis summaries as CSV and figures as high-resolution PNG files.

## Lab control platform (revision)

During revision, the separate bench tools were brought together in one web dashboard. It runs on the lab PC, and other devices can open it over the LAN or Tailscale.

<p align="center">
  <img src="media/HTDA_Control_Dashboard.png" alt="HTDA control dashboard, Home tab during a run" width="100%">
</p>

*All dashboard screenshots show illustrative dummy data, not experimental results.*

**Home tab, during a run.** The status bar along the top shows the run state, whether the OT-2 and flow board are connected, sensor health, elapsed and estimated experiment time, **Stop**, and the heater and pump power switches. **Key metrics** gives the mean ± SD across active channels: the positive and negative flow plateaus of the oscillatory signal (Q+ and Q−), peak-to-peak flow (P–P), temperature, and their CVs. **Live Flow & Temperature** plots the reciprocating flow and the temperature of all four channels, and **Channel Summary** lists the same values for each channel.

<p align="center">
  <img src="media/HTDA_Control_Opentrons.png" alt="HTDA control dashboard, Opentrons tab" width="100%">
</p>

**Opentrons tab.** **Protocol** sets the sampling schedule: equilibration time, interval, number of samples, and sample and media volumes. From these the dashboard calculates the run length and the tips, racks and plates needed. **Deck** places plates and tip racks by drag and drop, then asks for the layout to be confirmed on the robot. **Calibration tests** run single operations (tip, lid, resin block, sampling, media refill, one full cycle), each with a downloadable protocol. **Run** generates the protocol, uploads it to the OT-2, and highlights the current step while it runs. It can be paused, resumed or stopped.

<p align="center">
  <img src="media/HTDA_Control_PlateReader.png" alt="HTDA control dashboard, Plate Reader tab" width="100%">
</p>

**Plate Reader tab.** The live status panel shows the link, reader state and tray, and opens and closes the tray. **Protocol** sets one or more wavelengths and the block of wells to read, starts the endpoint absorbance read, and downloads the CSV. **Results** draws the plate as a heat map. In this example, rows A–D are channels 1–4 sampled over 12 time points, row E is a standard curve, and row F holds blanks.

1. **Camera and live-streaming:** a Raspberry Pi camera streams the bench live to the **Livestream** tab. Every viewer shares one stream, and focus and exposure can be changed while it runs.
2. **OT-2 control:** the **Opentrons** tab plans an experiment, generates the protocol and edits it, uploads it, then runs, pauses or stops it with live progress. A calibration test bank is included.
3. **Plate reader:** the **Plate Reader** tab connects to a BioTek Epoch 2 through Gen5, reads selected wells, plots the absorbance and exports CSV. **Process Data** converts OD readings into % release.
4. **New pump and dashboard:** the RMSP V6 leadscrew syringe pump (Tic T500) is set up, started and stopped from the dashboard, with live 4-channel flow rate and temperature, CSV recording, and power control with auto-off.

```powershell
cd HTDA_Control_Platform
python -m pip install -r requirements.txt
python run_htda.py   # dashboard at http://localhost:8765
```

See [`HTDA_Control_Platform/README.md`](HTDA_Control_Platform/README.md) for the architecture, hardware setup guides, tests, and provenance (source repository and commit).

## CFD and flow-design analysis

<p align="center">
  <img src="media/CFD_Simulation.gif" alt="CFD simulation of reciprocating flow" width="100%">
</p>

**[Open the CFD simulation video](media/CFD_Simulation.mp4)**

The CFD subproject includes a GPU-capable NVIDIA Warp implementation of a transient 2D reciprocating-flow model, a flow-rate sweep, post-processing scripts, a Jupyter notebook, cached numerical outputs, and an Ansys Workbench/Fluent 3D design study. The precomputed outputs are included so the results can be inspected without rerunning the simulations.

```powershell
cd HTDA_Cell_CFD_Sim
conda env create -f environment.yml
conda activate htda-cfd
python run_all.py
```

See [`HTDA_Cell_CFD_Sim/README.md`](HTDA_Cell_CFD_Sim/README.md) for model parameters, individual stages, hardware requirements, and limitations.

## Data availability and provenance

- Raw example workbooks are retained in `Example_data/`.
- RMSP source data, analysis scripts, figures, and validation outputs are retained in `HTDPA_RMSP_Files/`.
- Analysis and simulation scripts are retained alongside their cached outputs and notebooks.
- CAD and mesh/project files are retained in `CAD_files/` and `HTDA_Cell_CFD_Sim/Workbench/`.
- Protocol and labware definitions are retained in `Programming/`. The revised protocols, calibration tests and labware are in `HTDA_Control_Platform/OT_Protocls/` and `HTDA_Control_Platform/LabWare/`.
- The dashboard changelog is maintained in [`UI/CHANGELOG.md`](UI/CHANGELOG.md).
- Generated figures and exported summaries should be treated as derived data and should retain a clear link to their input workbook and analysis settings.

This repository is a research artifact for the associated manuscript. Experimental interpretation should use the manuscript and the documented analysis assumptions together with the files here. The CFD model is design-supporting and includes the limitations described in its subproject README; it is not a substitute for experimental validation.

## Citation

Please cite the associated *Digital Discovery* manuscript and identify the repository revision used for analysis. A formal citation record can be added here when the manuscript and repository release receive their final bibliographic information.

## Contact

**Self-Driving Laboratory (SDL5) Formulation**  
Acceleration Consortium  
University of Toronto

- Frantz Le Devedec (frantz.ledevedec@utoronto.ca)
- Mahdi Rastegardoost (m.rastegardoost@utoronto.ca)
- Zeqing Bao (zeqing.bao@utoronto.ca)
