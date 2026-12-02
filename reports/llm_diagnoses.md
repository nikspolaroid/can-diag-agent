# LLM diagnoses on held-out measurements

Model: `llama3.2:3b` via Ollama, generated with `python -m diag diagnose`. The true fault is shown for comparison only; it is not part of the prompt.

## case_e1f7bb18

- True fault: `nominal`
- Similarity vote: `nominal` (none)

```
Based on the provided evidence and documentation excerpts, I classify the root cause as:

Class: none
Root cause: None
Evidence:
* No abnormal windows found in the similarity search result.
* The measurement matches healthy operation (duration_s = 590.0).
* All feature values are within normal ranges or indicate no anomalies (e.g., speed_error_rpm, torque_ripple_Nm, phase_current_max_A, motor_temp_degC, etc.).
Recommendation: No further action is required as the drive appears to be operating within healthy parameters.
```

## case_7a6990f6

- True fault: `kp_too_high`
- Similarity vote: `kp_too_high` (calibration)

```
Class: calibration
Root cause: Kp_speed
Evidence:
* 290 of 290 neighbour votes (100 %) for the closest known fault pattern 'kp_too_high', which is classified as a calibration issue.
* The nominal value of Kp_speed is 0.3, but it appears to be set too high in this case (above nominal).
* Simulation with the measured Kp reproduces the oscillation and simulation with nominal Kp removes it.
Recommendation: Check and adjust the Kp_speed parameter according to the documentation's recommendation for coherent speed/torque/current limit-cycle oscillation.
```

## case_104fa1e3

- True fault: `derate_threshold_low`
- Similarity vote: `derate_threshold_low` (calibration)

```
Based on the provided evidence and documentation excerpts, I classify the root cause as:

Class: calibration
Root cause: T_derate_start_degC

Evidence:
* The similarity search result is 100% in favor of "derate_threshold_low" with a cosine distance of 1.00, indicating a strong match.
* The measurement summary shows abnormal windows (43 out of 59) and high values for motor temperature (max_motor_temp_degC = 81.7), which aligns with the pitfall described in the documentation excerpts regarding low-calibrated thresholds and sensor drift causing "derating at a normal-looking load".
* The feature meanings suggest that T_derate_start_degC is related to the calibrated threshold for derating, which could be too low if not properly adjusted.

Recommendation: Review and adjust the calibration of the temperature start point (T_derate_start_degC) according to the documentation's recommendation.
```

## case_a5ee2226

- True fault: `scaling_bug`
- Similarity vote: `scaling_bug` (software)

```
Class: software
Root cause: Speed_rpm scaling
Evidence:
* The similarity search result is the strongest evidence, and it matches a past case of "scaling_bug" (100% neighbour votes).
* The confirmed finding of that past case states that the root cause is due to Speed_rpm signal scaling.
* According to the documentation excerpts, if the power ratio `r_P` is outside the range 0.8–1.25 at meaningful power (> 5 kW), it means one of the four signals (Speed_rpm, Torque_Nm, PhaseCurrent_A, DcVoltage_V) is mis-scaled or wrong.
* The documentation also mentions that a mismatch in the torque-to-current ratio `r_I` points to a scaling or sensor problem on one of the two.

Recommendation: Check and adjust the Speed_rpm signal scaling according to the machine manual (section 1. Physical plausibility relations, step 1. Power balance).
```

## case_1952670e

- True fault: `frozen_signal`
- Similarity vote: `frozen_signal` (software)

```
Class: software
Root cause: MotorTemp_degC transmission
Evidence:
* The similarity search result is the strongest evidence, and it matches a past case of "frozen_signal" (software) with 100% neighbour votes.
* The measurement shows that motor temperature stops updating on CAN after t_fault, which is consistent with the root cause of MotorTemp_degC transmission.
* The documentation excerpts mention checking thermal causality, including verifying if MotorTemp_degC rises during low-current phases and follows a certain trend, which suggests that sensor issues or calibration problems could be contributing to the problem.
```

## case_b32ea50c

- True fault: `temp_sensor_drift`
- Similarity vote: `temp_sensor_drift` (hardware)

```
Class: hardware
Root cause: temp_sensor
Evidence:
* 95% of neighbour votes for the closest known fault pattern 'temp_sensor_drift' (hardware)
* Past case confirmed finding: Motor temperature sensor drifts upwards (+0.25 K/s) from t_fault, indicating a faulty motor temperature sensor.
* Documentation excerpt: likely_causes for DTC code 0x1002 (InverterOverTemp): temperature sensor fault (hardware), suggesting that the root cause is indeed related to the motor temperature sensor.

Recommendation: Inspect and replace the motor temperature sensor if necessary.
```

## case_9fa1a9ce

- True fault: `overload`
- Similarity vote: `overload` (application)

```
Class: application
Root cause: overload
Evidence:

* The similarity search result is the strongest evidence, and it matches a past case of mechanical overload (100% neighbour votes).
* Abnormal windows were found in 47 out of 59 measurements, indicating an issue with the drive's operation.
* The most abnormal window has a speed error of 751.58 rpm, torque ripple of 1.96 Nm, and phase current max A of 244.93 A, which are all indicative of excessive load on the motor.

Recommendation: Check for mechanical issues that may be causing an overload condition, such as blocked pumps or other external factors affecting the drive's operation.
```
