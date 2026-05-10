(sde:clear)


(define Lc  @Lc@)
(define Lg  @Lg@)
(define Tch  @Tch@)
(define Tox  @Tox@)
(define Tpass  @Tpass@)
(define Nc @Nc@)
(define Xo @Xo@)
(define Yo @Yo@)
(define Xs @Xs@)
(define Ys @Ys@)
(define Tm @Tm@)
(define Lx @Lx@)


(sdegeo:create-rectangle (position (- 0 Tpass)    0.00  0.00)   (position   0.00  Lc   0.00)  "HfO2"    "Box1")
(sdegeo:create-rectangle (position 0.00 0.00 0.00)   (position Tch Lc    0.00)    "Silicon"    "Channel1")
(sdegeo:create-rectangle (position  Tch    (- 0 Lx)  0.00)   (position   (+ Tch Tox)  (+ Lc Lx)  0.00)  "HfO2"    "Box2")
(sdegeo:create-rectangle (position (+ Tch Tox) (* 0.5 (- Lc Lg))  0.00)   (position  (+(+ Tch Tox) Tm)  (- Lc (* 0.5 (- Lc Lg)))  0.00)  "Gold"    "Gate1")

;(sdegeo:create-rectangle (position (- 0 Tm) (* 0.5 (- Lc Lg))  0.00)   (position   Tox  (- Lc (* 0.5 (- Lc Lg)))  0.00)  "Gold"    "Gate1")
;(sdegeo:create-rectangle (position 0.00    0.00  0.00)   (position   Tox  Lc   0.00)  "HfO2"    "Box1")
;(sdegeo:create-rectangle (position Tox 0 0.00)   (position (+ Tox Tc) Lc    0.00)    "Silicon"    "Channel1")
;(sdegeo:create-rectangle (position (+ Tox Tc)    0.00  0.00)   (position   (+ (* 2 Tox) Tc)  Lc   0.00)  "HfO2"    "Box2")

;--- source
(sdegeo:create-rectangle (position (- Tch Tm) (- 0.00 Lx)  0.00)   (position   Tch  0.00 0.00)  "Titanium"    "Source")

;--- drain
(sdegeo:create-rectangle (position (- Tch Tm)  Lc  0.00)   (position   Tch  (+ Lc Lx) 0.00)  "Titanium"    "Drain")


(sdedr:define-constant-profile "Phosphorus_cha_1" "PhosphorusActiveConcentration" Nc)
(sdedr:define-constant-profile-region "Phosphorus_cha_1_DP" "Phosphorus_cha_1" "Channel1")


(sdegeo:define-contact-set "Gate_h"         4.0  (color:rgb 1.0 0.0 0.0 ) "##" )
(sdegeo:define-contact-set "Drain_h"        4.0  (color:rgb 1.0 0.0 0.0 ) "||" )
(sdegeo:define-contact-set "Source_h"       4.0  (color:rgb 1.0 0.0 0.0 ) "==" )

(sdegeo:set-current-contact-set "Gate_h")
(sdegeo:define-2d-contact (find-edge-id (position (+ (+ Tch Tox) Tm) (* 0.5 Lc)  0.00)) "Gate_h")

(sdegeo:set-current-contact-set "Source_h")
(sdegeo:define-2d-contact (find-edge-id (position   (- Tch Tm)  (- 0 (* 0.5 Lx)) 0.00)) "Source_h")
(sdegeo:set-current-contact-set "Drain_h")
(sdegeo:define-2d-contact (find-edge-id (position   (- Tch Tm)  (+ Lc (* 0.5 Lx)) 0.00)) "Drain_h")

;-----------------------------------mesh strategy------------------------------------------------------------------

(sdedr:define-refinement-size "Si_Mesh1" Xs Ys  (* 0.5 Xs) (* 0.5 Ys) )
(sdedr:define-refinement-material "Si_Mesh_PL1" "Si_Mesh1" "Silicon" )

(sdedr:define-refinement-size "Si_Mesh2" Xo Yo  (* 0.5 Xo) (* 0.5 Yo) )
(sdedr:define-refinement-material "Si_Mesh_PL2" "Si_Mesh2" "HfO2" )

(sdedr:define-refinement-size "Si_Mesh3" Xo Yo  (* 0.5 Xo) (* 0.5 Yo) )
(sdedr:define-refinement-material "Si_Mesh_PL3" "Si_Mesh3" "Gold" )

(sdedr:define-refinement-size "Si_Mesh4" Xo Yo  (* 0.5 Xo) (* 0.5 Yo) )
(sdedr:define-refinement-material "Si_Mesh_PL4" "Si_Mesh4" "Titanium" )


(sde:save-model "n@node@")
(sde:build-mesh "n@node@")

