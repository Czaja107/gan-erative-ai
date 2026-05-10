File {
	grid    = "@tdr@"
	current	= "@plot@"
	plot    = "@tdrdat@"
	output  = "@log@"
        param   = "@parameter@"
}
Electrode {	  
	{ name="Drain_h"  voltage=0.0  Resistor= @Rc@ #offset Vd(easy for Id Vg
        }  
	
        { name="Source_h"  voltage=0.0 Resistor= @Rc@
        }  
	
	{name="Gate_h" voltage=@Vmg@ barrier=@<workfunction>@ #Builtin poten-> threshold voltage		
        } 
       
}


Physics {
        Mobility ( 
                DopingDep 
		Enormal 
		HighFieldSaturation
		)
        Recombination (
		SRH(DopingDep) 
		Band2Band(Model=Nonlocalpath1)
		)
        EffectiveIntrinsicDensity(oldSlotboom)

}


Physics (MaterialInterface="Silicon/HfO2") {

  Traps (
    (hNeutral Uniform fromCondBand
      EnergyMid=@E@ EnergySig=@Es@ Conc=@trap@
      eJfactor=@JF@ TrapVolume=@TV@
      eXsection=@<x*1E-15>@ hXsection=@<x*1E-15>@
      HuangRhys=3 PhononEnergy=0.06
  )

*  (FixedCharge Conc=1e13)
  )

}

*Physics (MaterialInterface = "Silicon/HfO2"){
*Traps (hNeutral Uniform fromCondBand EnergyMid = @E@ EnergySig=@Es@ Conc=@trap@
*eJfactor = @JF@ TrapVolume=@TV@ eXsection=@<x*1E-15>@ hXsection=@<x*1E-15>@ HuangRhys=3 PhononEnergy=0.06)
*FixedCharge (Conc=2e16)
*}
#

*Physics (Material="Silicon") {
*  Traps (
*    (Acceptor Level fromCondBand
*      Conc=@<F*1.613>@ EnergyMid=@Em@
*      eXsection=@<x*9.5E-15>@ hXsection=@<y*9.5E-14>@)
*
*    (Acceptor Level fromCondBand
*      Conc=@<F*0.9>@ EnergyMid=@Em@
*      eXsection=@<x*5E-15>@ hXsection=@<y*5E-14>@)
*
*    (Donor Level fromValBand
*      Conc=@<F*0.9>@ EnergyMid=@Em@
*      eXsection=@<x*3.23E-14>@ hXsection=@<y*3.23E-15>@)
*  )
*}

*Physics (material="Silicon") {
*Traps (Acceptor Level fromCondBand Conc=@<F*1.613>@ EnergyMid=@Em@ eXsection=@<x*9.5E-15>@ *hXsection=@<y*9.5E-14>@)
*Acceptor Level fromCondBand Conc=@<F*0.9>@ EnergyMid=@Em@ eXsection=@<x*5E-15>@ hXsection=@<y*5E-14>@)
*Donor Level fromValBand Conc=@<F*0.9>@ EnergyMid=@Em@ eXsection=@<x*3.23E-13 >@ *hXsection=@<y*3.23E-14>@)
*}
#

Plot {
  eDensity hDensity
  eCurrent hCurrent
  ElectricField
  eQuasiFermi hQuasiFermi
  Potential Doping SpaceCharge
  SRH Auger
  AvalancheGeneration
  eMobility hMobility
  DonorConcentration AcceptorConcentration
  Doping
  eVelocity hVelocity
  BandGap
  ConductionBandEnergy   ValenceBandGap
  Band2BandGeneration   eBand2BandGeneration  hBand2BandGeneration
  eQuasiFermi    hQuasiFermi
}

CurrentPlot{
	ElectricField/Vector((0,0.0001))
	ElectrostaticPotential((0,0.0001))
	ElectricField/Vector((0.005,0.0001))
	ElectrostaticPotential((0.005,0.0001))
	ElectricField/Vector((-0.005,0.0001))
	ElectrostaticPotential((-0.005,0.0001))

}

Math {
	Extrapolate		*Used for the quasistationary solution.
	Derivatives		*Turns on Mobility analytical derivatives.
	AvalDerivatives		*Turns on Avalanche analytical derivatives.
	RelErrControl		*Switches absolute error to ErReff parameter.
	Iterations=25		*Max. number of steps without solution. #possible divergence
	Notdamped=100		*Number of iteration RHS-norm can increase.
        NewDiscretization
}

Math 
{
	-CheckUndefinedModels}



Solve {
     	poisson
    	coupled {poisson electron hole}


	quasistationary ( InitialStep=0.01
        	MaxStep=0.02 Minstep=1e-6
        	Goal {name="Drain_h" voltage=@Vds@} ) 
		{
           	coupled {poisson electron hole }
		}
    

 	poisson
    	coupled {poisson electron hole}

	NewCurrentFile="IdVg_"
	quasistationary ( InitialStep=0.01 #[0.007 ++]
        	MaxStep=0.02 Minstep=1e-6
        	Goal {name="Gate_h" voltage=@Vgs@} ) 
		{
           	coupled {poisson electron hole }
		CurrentPlot( Time=(Range=(0 1) Intervals= 200)  )
}
}

