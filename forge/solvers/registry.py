from forge.solvers import civil, electrical, mechanical, structural

MODELS = {m.name: m for m in [structural.beam, structural.timber_beam, structural.column, structural.rc_beam, structural.truss,
                              mechanical.bracket, mechanical.shaft, mechanical.pressure_vessel, mechanical.insulation, mechanical.pipe_flow,
                              electrical.cable, civil.retaining_wall, civil.channel, civil.footing]}
