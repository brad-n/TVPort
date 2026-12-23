namespace Ryujinx.Graphics.Shader
{
    public enum ShaderStage : byte
    {
        Compute,
        Vertex,
        TessellationControl,
        TessellationEvaluation,
        Geometry,
        Fragment,

        Count,
    }

    public static class ShaderStageExtensions
    {
        extension(ShaderStage shaderStage)
        {
            /// <summary>
            /// Checks if the shader stage supports render scale.
            /// nxnative: the resolution-scaling code itself is emitted only when the profile key shader_no_rescale is 0
            /// (IGpuAccessor.QueryHostRenderScaleOne), for the engine-wide resolution scale (nvn_rscale.inc).
            /// </summary>
            public bool SupportsRenderScale =>
                shaderStage is ShaderStage.Vertex or ShaderStage.Fragment or ShaderStage.Compute;
            
            /// <summary>
            /// Checks if the shader stage is vertex, tessellation or geometry.
            /// </summary>
            public bool IsVtg => 
                shaderStage is ShaderStage.Vertex or
                    ShaderStage.TessellationControl or
                    ShaderStage.TessellationEvaluation or
                    ShaderStage.Geometry;
        }
        
    }
}
