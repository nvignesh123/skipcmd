from cmdskip import cfg , include, fd

cfg["time"].extend([
    "$PROJECT_ROOT/ctests/*"  , 
])

# cfg["time"].extend(fd("*","$PROJECT_ROOT",opts="-gHL -t f"))


# include("$PROJECT_ROOT/projcfg/common.py")
