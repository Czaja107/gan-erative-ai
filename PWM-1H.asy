Version 4
SymbolType BLOCK
RECTANGLE Normal 32 64 -48 -63
WINDOW 0 -8 -95 Bottom 2
WINDOW 3 -8 -95 Top 2
WINDOW 39 -58 80 Left 2
WINDOW 40 -59 103 Left 2
SYMATTR Value PWM-1H
SYMATTR SpiceLine fsw=50k phase=0 D=0.95 tr=10n tf=10n
SYMATTR SpiceLine2 Vg_H={Vg_H} Vg_L={Vg_L} Vout={Vout} Rso=0 Rsi=0 f02=5k GA=5k ts=100u Vref=0.5 Vo=-0.1
SYMATTR Prefix X
SYMATTR ModelFile SS PWM-1H.lib
PIN 32 -32 RIGHT 0
PINATTR PinName AH1
PINATTR SpiceOrder 1
PIN 32 0 RIGHT 0
PINATTR PinName AH0
PINATTR SpiceOrder 2
PIN 32 32 RIGHT 0
PINATTR PinName FB
PINATTR SpiceOrder 3
